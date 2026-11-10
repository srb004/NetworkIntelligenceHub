"""Per-agent, `as_of`-safe LangChain tool binding.

Where this sits in the flow:
    nih.tools.registry (47 `ToolSpec`s) -> [this module] -> every specialist
    node in nih.agents.nodes (via `nih.agents.nodes._specialist_base`).

What it does:
    For one agent name, builds the LangChain `StructuredTool`s it is allowed
    to call: each tool's `as_of` field is stripped from the schema the LLM
    sees and re-bound via closure instead, so the LLM can neither see nor
    override the investigation's replay clock. Also enforces a per-agent
    tool-call budget, caches repeated identical calls within one specialist's
    turn (M5-B, speed), and emits a `TraceEvent` for every call.

Key domain notes:
    - `extra="forbid"` on the stripped args model is what makes principle #2
      ("as_of cannot be bypassed") testable: an LLM tool-call payload that
      somehow includes `as_of` fails pydantic validation before the real
      handler ever runs. The handler closure itself also never accepts an
      `as_of` parameter from its caller -- it is bound by closure, not
      threaded through -- so there is no code path through which a
      caller-supplied value could reach the underlying `nih.tools.*` call.
    - Q01-Q20 query-template tools (`registry.QUERY_TEMPLATE_TOOL_SPECS`) use
      a different handler calling convention (`run_query_template(query_id,
      params, as_of, backend)`) than every hand-written tool
      (`handler(**kwargs, as_of=..., backend=...)`) -- detected here via
      `functools.partial` introspection, not hardcoded per tool name.
    - This module does not decide root cause or actions; it only exposes
      already-tested `nih.tools.*` functions to one agent's tool-calling loop.
    - The per-call cache is keyed by `(tool_name, repr(sorted(kwargs)))` and
      lives for exactly one `bind_tools_for` invocation (one specialist's
      turn) -- never shared across the parallel `Send` fan-out, so there is
      no cross-thread mutable-state risk. A cache hit does not count against
      the tool-call budget (the point is to make a repeated call free, not
      merely cheaper) and emits a `kind="decision"` trace event instead of a
      duplicate `tool_call`/`tool_result` pair.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ConfigDict, create_model

from nih.agents.state import TraceEvent
from nih.agents.timeline import conclusion_from_evidence
from nih.config.constants import AGENT_TOOL_BUDGET, MAX_TOOL_CALLS_PER_AGENT
from nih.tools.query_library import run_query_template
from nih.tools.registry import ToolSpec, get_tool, list_tools

logger = logging.getLogger(__name__)

# One entry per RCA specialist (see nih.agents.state.SPECIALIST_AGENT_NAMES),
# built from taxonomy.csv's `routed_to_agent` column plus the task's explicit
# per-agent tool lists (docs/02_architecture.md's "Agent design" section),
# plus one additional entry for ask_agent (ASK2, below -- not an RCA
# specialist, built programmatically rather than hand-curated). Every name
# here is checked against nih.tools.registry.list_tools() by
# tests/test_agents_tooling_allowlist.py, so a typo fails CI immediately.
AGENT_TOOL_ALLOWLIST: dict[str, list[str]] = {
    "ran_agent": [
        "get_site_kpis",
        "get_cell_kpis",
        "get_kpi_baseline",
        "get_neighbors_with_headroom",
        "get_active_alarms",
        "get_site_context",
        "get_ring_members",
    ],
    "transport_agent": [
        "get_csr_transport",
        "compare_rings",
        "utilisation_history",
        "get_active_alarms",
        "get_ring_members",
        "get_site_context",
    ],
    "change_agent": [
        "get_recent_changes",
        "get_sw_footprint",
        "get_sw_state",
        "get_ring_members",
    ],
    "power_weather_agent": [
        "get_power_status",
        "get_weather_alerts",
        "get_active_alarms",
    ],
    "event_context_agent": [
        "get_events",
        "get_care_contacts",
    ],
    "core_agent": [
        "get_core_alarms",
        "get_site_kpis",
    ],
    "knowledge_agent": [
        "search_knowledge",
        "get_document",
    ],
}

# ask_agent (ASK2 Part 1) is deliberately near-unrestricted -- unlike the 7
# RCA specialists' curated, narrow allow-lists, it answers arbitrary
# free-text questions, so it needs almost every read-only tool. Excluded:
# action-recommendation tools (check_action/rank_actions) -- out of scope
# for a Q&A agent; action eligibility is the RCA report's job, not chat's.
_ASK_AGENT_EXCLUDED_TOOLS = frozenset({"check_action", "rank_actions"})

AGENT_TOOL_ALLOWLIST["ask_agent"] = sorted(
    spec.name for spec in list_tools() if spec.name not in _ASK_AGENT_EXCLUDED_TOOLS
)


class ToolBudgetExceededError(Exception):
    """Raised when an agent's tool-calling loop exceeds its per-run budget."""


@dataclass
class ToolCallBudget:
    """A shared, mutable call counter for one specialist's tool-calling loop.

    A plain int can't be shared across the several `StructuredTool` closures
    built for one agent -- this small object is the thing they all close
    over instead.
    """

    limit: int
    calls_made: int = field(default=0)

    def check_and_increment(self, tool_name: str) -> None:
        """Raise `ToolBudgetExceededError` if `limit` is already reached, else count one call.

        Args:
            tool_name: The tool about to be called, for the error message.

        Raises:
            ToolBudgetExceededError: If `calls_made >= limit`.
        """
        if self.calls_made >= self.limit:
            raise ToolBudgetExceededError(
                f"{tool_name}: call budget ({self.limit}) exhausted for this agent"
            )
        self.calls_made += 1


def _strip_as_of(args_model: type[BaseModel]) -> type[BaseModel]:
    """Rebuild `args_model` with its `as_of` field removed and `extra='forbid'`.

    `extra='forbid'` means an LLM tool-call payload that still includes
    `as_of` fails validation before the real handler runs -- the enforcement
    mechanism behind principle #2 ("as_of cannot be bypassed").

    Args:
        args_model: A `nih.tools.*` pydantic args model (always has `as_of`).

    Returns:
        A new pydantic model with every field of `args_model` except `as_of`.
    """
    fields: dict[str, Any] = {
        name: (info.annotation, info)
        for name, info in args_model.model_fields.items()
        if name != "as_of"
    }
    return create_model(
        f"{args_model.__name__}NoAsOf", __config__=ConfigDict(extra="forbid"), **fields
    )


def _is_query_template(spec: ToolSpec) -> bool:
    """Whether `spec` is one of the Q01-Q20 query-template tools (different call convention)."""
    return isinstance(spec.handler, partial) and spec.handler.func is run_query_template


def _cache_key(tool_name: str, llm_kwargs: dict[str, Any]) -> tuple[str, str]:
    """A stable, hashable key for one (tool, args) call within a specialist's turn."""
    return tool_name, repr(sorted(llm_kwargs.items(), key=lambda kv: kv[0]))


def _make_handler(
    spec: ToolSpec,
    bound_as_of: datetime,
    agent_name: str,
    budget: ToolCallBudget,
    emit: Callable[[TraceEvent], None],
    cache: dict[tuple[str, str], Any],
) -> Callable[..., Any]:
    """Build the closure a `StructuredTool` calls -- `as_of` bound, budget/trace enforced.

    Args:
        spec: The underlying tool's registry entry.
        bound_as_of: The investigation's replay clock, bound by closure --
            never a parameter the LLM-facing signature accepts.
        agent_name: The dispatched specialist's name (for trace events).
        budget: This agent's shared tool-call counter.
        emit: Callback to record a `TraceEvent` (e.g. `get_stream_writer()`).
        cache: This specialist turn's shared (tool_name, args) -> result cache
            -- a repeated identical call is free (no budget consumed, no
            duplicate tool_call/tool_result pair emitted).

    Returns:
        A function taking only the LLM-facing (as_of-stripped) kwargs.
    """
    is_query_template = _is_query_template(spec)

    def _invoke(**llm_kwargs: Any) -> Any:
        key = _cache_key(spec.name, llm_kwargs)
        if key in cache:
            emit(
                TraceEvent(
                    ts=datetime.now(),
                    node=agent_name,
                    kind="decision",
                    message=f"{spec.name}({llm_kwargs}) -- cache hit, no budget consumed",
                )
            )
            return cache[key]

        budget.check_and_increment(spec.name)
        emit(
            TraceEvent(
                ts=datetime.now(),
                node=agent_name,
                kind="tool_call",
                message=f"{spec.name}({llm_kwargs})",
            )
        )
        try:
            if is_query_template:
                result = spec.handler(params=llm_kwargs, as_of=bound_as_of)
            else:
                result = spec.handler(as_of=bound_as_of, **llm_kwargs)
        except Exception as exc:
            emit(
                TraceEvent(
                    ts=datetime.now(),
                    node=agent_name,
                    kind="error",
                    message=f"{spec.name} failed: {exc}",
                )
            )
            raise
        result_evidence = getattr(result, "evidence", [])
        evidence_ids = [e.evidence_id for e in result_evidence]
        emit(
            TraceEvent(
                ts=datetime.now(),
                node=agent_name,
                kind="tool_result",
                message=f"{spec.name} -> {len(evidence_ids)} evidence item(s)",
                evidence_ids=evidence_ids,
                conclusion=conclusion_from_evidence(result_evidence),
            )
        )
        cache[key] = result
        return result

    return _invoke


def bind_tools_for(
    agent_name: str,
    as_of: datetime,
    emit: Callable[[TraceEvent], None],
    budget_limit: int | None = None,
) -> tuple[list[StructuredTool], ToolCallBudget]:
    """Build the `as_of`-safe, budget-capped LangChain tools for one specialist.

    Args:
        agent_name: One of `AGENT_TOOL_ALLOWLIST`'s keys.
        as_of: The investigation's replay clock -- bound into every tool via
            closure, never exposed on the LLM-facing schema.
        emit: Callback to record a `TraceEvent` per tool call/result/error.
        budget_limit: Max tool calls this agent may make this run. Defaults to
            `AGENT_TOOL_BUDGET.get(agent_name, MAX_TOOL_CALLS_PER_AGENT)` --
            a tighter override for the narrower-allow-list agents, the
            6-call default for the rest.

    Returns:
        `(tools, budget)` -- `tools` ready for `model.bind_tools(tools)`;
        `budget` the shared counter those tools' closures enforce against.

    Raises:
        KeyError: If `agent_name` isn't in `AGENT_TOOL_ALLOWLIST`, or one of
            its listed tool names isn't registered.
    """
    if budget_limit is None:
        budget_limit = AGENT_TOOL_BUDGET.get(agent_name, MAX_TOOL_CALLS_PER_AGENT)
    budget = ToolCallBudget(limit=budget_limit)
    cache: dict[tuple[str, str], Any] = {}
    tools: list[StructuredTool] = []
    for tool_name in AGENT_TOOL_ALLOWLIST[agent_name]:
        spec = get_tool(tool_name)
        stripped_args_model = _strip_as_of(spec.args_model)
        handler = _make_handler(spec, as_of, agent_name, budget, emit, cache)
        tools.append(
            StructuredTool.from_function(
                func=handler,
                name=spec.name,
                description=spec.description,
                args_schema=stripped_args_model,
            )
        )
    return tools, budget
