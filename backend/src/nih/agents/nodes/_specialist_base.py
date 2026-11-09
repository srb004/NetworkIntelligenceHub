"""Shared two-phase tool-calling loop every specialist node delegates to.

Where this sits in the flow:
    nih.agents.tooling (as_of-safe, budget-capped tools) -> [this module] ->
    every nih.agents.nodes.{ran_agent,transport_agent,change_agent,
    power_weather_agent,event_context_agent,core_agent,knowledge_agent}.

What it does:
    `run_specialist(...)` is the ~40-line engine every specialist node file
    calls with its own name and prompt: Phase 1 is a manual, budget-capped
    `bind_tools` loop; Phase 2 is one `with_structured_output` call that
    extracts cited `Finding`s from the accumulated transcript. This is not a
    graph node itself -- it exists purely so the seven thin node files don't
    each duplicate this loop.

Key domain notes:
    - Two LLM calls per turn-cycle (tool-calling, then structured
      extraction), not one: `with_structured_output` cannot share one model
      instance with an open-ended tool-calling loop in the installed
      langchain-openai version (confirmed from source during M5-A planning).
    - The whole function is exception-safe by contract: callers (the public
      node functions) wrap it in `try/except Exception` so a specialist
      failure degrades to an `AgentError`, it never crashes the graph.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from pydantic import BaseModel, Field

from nih.agents.llm_usage import invoke_structured_tracked, invoke_tracked
from nih.agents.state import Finding, InvestigationState, TraceEvent, UsageRecord
from nih.agents.tooling import ToolBudgetExceededError, bind_tools_for
from nih.agents.trace import append_trace
from nih.llm.factory import get_chat_model
from nih.tools.evidence import Evidence

_PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"


class SpecialistFindings(BaseModel):
    """Structured-output schema for a specialist's Phase-2 extraction call."""

    findings: list[Finding] = Field(default_factory=list)


def _render_prompt(agent_name: str, addendum_filename: str) -> str:
    """Concatenate the shared specialist preamble with one agent's addendum.

    Args:
        agent_name: The specialist's node name, e.g. "transport_agent".
        addendum_filename: The per-agent prompt file under `agents/prompts/`,
            e.g. "transport_agent.md".

    Returns:
        The combined system prompt text.
    """
    base = (_PROMPTS_DIR / "specialist_base.md").read_text(encoding="utf-8")
    addendum = (_PROMPTS_DIR / addendum_filename).read_text(encoding="utf-8")
    return f"{base}\n\n---\n\n{addendum}"


def _build_context_message(state: InvestigationState) -> str:
    """Build the concrete, structured context a specialist needs to call tools correctly.

    The free-text `question` alone (e.g. "Riverside cluster is degrading
    during the concert...") names no real site/ring/cell id a tool call can
    use -- without this, a specialist has been observed inventing plausible-
    sounding but nonexistent identifiers (e.g. treating "Riverside" itself as
    a `site_id`) instead of calling a tool with the real ones. This message
    gives it the actual scoped incident (ring, sites, detected symptoms) so
    every tool call it makes can use real ids.
    """
    lines = [f"Question: {state.request.question}", f"Replay clock (as_of): {state.request.as_of}"]
    incident = state.request.incident
    if incident is not None:
        lines.append(
            "Candidate incident: "
            f"ring_id={incident.ring_id!r}, site_ids={incident.site_ids}, "
            f"scope={incident.scope}, detected symptoms={incident.top_symptoms}. "
            "Use these real ids in your tool calls -- never invent a site/ring/cell id "
            "from the question's wording."
        )
    else:
        lines.append("No candidate incident was detected; investigate from the question alone.")
    return "\n".join(lines)


# How many individual rows of an Evidence's data to show the model per tool
# result, and how long each rendered row line may be -- a count/summary alone
# (e.g. "16 changes") isn't enough for a specialist to name the *specific*
# suspect record (a change's summary/build, a specific alarm's probable
# cause); row-level detail is what citation and real reasoning need, capped
# so an alarm-heavy result (dozens of rows) doesn't flood the transcript.
_MAX_ROWS_SHOWN_PER_EVIDENCE = 8
_MAX_ROW_TEXT_LENGTH = 220


def _render_row(row: dict[str, object]) -> str:
    """Render one evidence row as a compact `key=value, ...` line, truncated if long."""
    text = ", ".join(f"{k}={v}" for k, v in row.items())
    return text if len(text) <= _MAX_ROW_TEXT_LENGTH else f"{text[:_MAX_ROW_TEXT_LENGTH]}..."


def _tool_message_summary(result: object) -> str:
    """A compact text summary of a tool result, for the Phase-1 transcript.

    Specialists reason over this text, not the raw `ToolResult` object.
    Includes each evidence item's `title`/`summary` (the aggregate numbers)
    AND a sample of its individual `rows` (the specific records a specialist
    needs to name a suspect change/alarm/build, not just a count of them).
    """
    evidence = getattr(result, "evidence", None)
    warnings = getattr(result, "warnings", None)
    if evidence is not None:
        lines: list[str] = []
        for e in evidence:
            lines.append(f"- [{e.evidence_id}] {e.title}: {e.summary}")
            shown = e.rows[:_MAX_ROWS_SHOWN_PER_EVIDENCE]
            for row in shown:
                lines.append(f"    row: {_render_row(row)}")
            remaining = e.row_count - len(shown)
            if remaining > 0:
                lines.append(f"    ... ({remaining} more row(s) not shown)")
        if warnings:
            lines.extend(f"(warning: {w})" for w in warnings)
        return "\n".join(lines) if lines else "no evidence returned"
    return str(result)


def run_specialist(
    agent_name: str,
    addendum_filename: str,
    state: InvestigationState,
    emit: None = None,
) -> dict[str, object]:
    """Run one specialist's two-phase tool-calling + structured-extraction turn.

    Step 1: bind this agent's allow-listed, `as_of`-safe tools
        (`nih.agents.tooling.bind_tools_for`).
    Step 2: Phase 1 -- a manual `bind_tools` loop, budget-capped. Each tool
        result's evidence is collected; the loop stops when the model
        answers with no further tool call, or the budget is exhausted.
    Step 3: Phase 2 -- one `with_structured_output(SpecialistFindings)` call
        over the accumulated transcript, instructed to cite only evidence_ids
        the agent actually saw this turn.

    Args:
        agent_name: This specialist's node name (also its allow-list key and
            its prompt addendum's basename).
        addendum_filename: The per-agent prompt file under
            `agents/prompts/`, e.g. "transport_agent.md".
        state: The current `InvestigationState` (reads `request`; `evidence`
            is read-only context, never mutated in place here).
        emit: Unused placeholder (trace events are returned in the result
            dict instead, so the caller controls when the stream writer is
            invoked); kept for interface symmetry with `bind_tools_for`.

    Returns:
        A dict with keys `evidence` (new `Evidence` gathered this turn),
        `findings` (cited `Finding`s), `trace` (`TraceEvent`s to emit), and
        `usage` (`UsageRecord`s for both LLM calls this turn made).
    """
    del emit  # trace events are built and returned, not side-effected here
    as_of = state.request.as_of
    trace: list[TraceEvent] = []
    usage: list[UsageRecord] = []
    started = TraceEvent(
        ts=datetime.now(), node=agent_name, kind="started", message="investigating"
    )
    append_trace(trace, started)
    new_evidence: dict[str, Evidence] = {}

    def _record(event: TraceEvent) -> None:
        append_trace(trace, event)

    tools, budget = bind_tools_for(agent_name, as_of, _record)
    model = get_chat_model().bind_tools(tools)
    tools_by_name = {t.name: t for t in tools}

    system_prompt = _render_prompt(agent_name, addendum_filename)
    messages: list[BaseMessage] = [
        SystemMessage(system_prompt),
        HumanMessage(_build_context_message(state)),
    ]

    # Phase 1: tool-calling loop. +1 extra turn lets the model answer with no
    # tool call at all once it has gathered enough evidence.
    for _ in range(budget.limit + 1):
        ai_msg = invoke_tracked(model, messages, agent_name, usage)
        messages.append(ai_msg)
        if not isinstance(ai_msg, AIMessage) or not ai_msg.tool_calls:
            break
        for call in ai_msg.tool_calls:
            tool = tools_by_name.get(call["name"])
            if tool is None:
                messages.append(
                    ToolMessage(f"unknown tool {call['name']!r}", tool_call_id=call["id"])
                )
                continue
            try:
                result = tool.invoke(call["args"])
            except ToolBudgetExceededError as exc:
                messages.append(ToolMessage(str(exc), tool_call_id=call["id"]))
                continue
            except Exception as exc:
                # Fed back to the model (not re-raised) so it can retry with corrected
                # args within its remaining budget -- e.g. a wrong/extra parameter.
                messages.append(ToolMessage(f"tool call failed: {exc}", tool_call_id=call["id"]))
                continue
            for ev in getattr(result, "evidence", []):
                new_evidence[ev.evidence_id] = ev
            messages.append(ToolMessage(_tool_message_summary(result), tool_call_id=call["id"]))

    # Phase 2: a separate structured-output call to extract cited Findings.
    extraction_prompt = (
        "Summarize your investigation as cited Findings. You saw this evidence "
        f"this turn (cite ONLY these evidence_ids, never invent one): "
        f"{sorted(new_evidence)}"
    )
    extracted = invoke_structured_tracked(
        get_chat_model(),
        SpecialistFindings,
        [*messages, HumanMessage(extraction_prompt)],
        agent_name,
        usage,
    )
    findings = [f.model_copy(update={"agent_name": agent_name}) for f in extracted.findings]

    append_trace(
        trace,
        TraceEvent(
            ts=datetime.now(),
            node=agent_name,
            kind="completed",
            message=f"{len(findings)} finding(s), {len(new_evidence)} evidence item(s)",
        ),
    )
    return {"evidence": new_evidence, "findings": findings, "trace": trace, "usage": usage}
