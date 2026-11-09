"""The "Ask the Network" agent: a small, tool-calling Q&A agent (ASK2).

Where this sits in the flow:
    nih.agents.tooling (as_of-safe, budget-capped tools) -> [this module] ->
    nih.api.routers.ask ("Ask the Network" SSE endpoint, `POST /api/ask/stream`).

What it does:
    `run_ask_agent` answers one free-text network question with a two-phase
    turn, the same shape `nih.agents.nodes._specialist_base.run_specialist`
    uses for the RCA specialists: Phase 1 is a manual, budget-capped
    `bind_tools` loop that may call any of the ~47 registered read-only
    tools (hand-written tools plus the Q01-Q20 approved query templates);
    Phase 2 is one `with_structured_output` call that extracts a short
    answer, 0-2 result tables, follow-up questions, and an optional "open
    Root Cause AI instead" suggestion from the accumulated transcript. This
    is NOT a LangGraph node -- it never reads/writes `InvestigationState`,
    and takes an explicit `emit` callback (the same one `bind_tools_for`
    already accepts) instead of relying on a live graph's stream writer.

Key domain notes:
    - Strict-schema-safe boundary: only `AskAgentExtraction` (the Phase-2,
      LLM-facing schema) must stay flat (no `dict[str, Any]`, no nested
      free-form object) -- the same constraint `nih.tools.ask.AskParam`
      documents, needed because Azure's strict structured-output mode
      rejects a schema it can't express `additionalProperties: false` for.
      `AskAgentAnswer`, the function's return value, is a normal API/SSE
      payload that is never itself passed to `with_structured_output`, so it
      is free to carry `rows: list[dict[str, Any]]` exactly like
      `nih.tools.evidence.Evidence.rows` already does.
    - `tools_used`, the final table selection, and "exactly 3 follow-up
      questions" are all enforced in Python after the LLM call, never
      trusted to the model's self-report -- the model is not asked which
      tools it used (the trace already says so, authoritatively), and
      `list[str]` length constraints (`min_length`/`max_length`) are not
      used on `AskAgentExtraction` because `minItems`/`maxItems` are not a
      confirmed-supported keyword under OpenAI/Azure strict mode.
    - Conversation memory (the last few turns, resent by the frontend) is
      injected as a flat text block in the context message, never as
      reconstructed `HumanMessage`/`AIMessage` objects standing in for prior
      turns -- a prior turn's original tool-call transcript is not
      available to resend, and OpenAI's API requires any assistant message
      with `tool_calls` to be immediately followed by matching `tool`-role
      messages, which a partial replay cannot provide.
    - The "suggest Root Cause AI instead" decision is trusted entirely to
      the LLM via `ask_agent.md`'s prompt instructions plus the
      `suggest_rca`/`rca_suggestion_reason` schema fields -- no Python
      keyword-matching heuristic, consistent with how this codebase already
      trusts LLM judgment for other open-ended calls (e.g. the supervisor's
      `DispatchDecision`).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage, ToolMessage
from pydantic import BaseModel, Field, ValidationError

from nih.agents.llm_usage import invoke_structured_tracked, invoke_tracked
from nih.agents.state import TraceEvent, UsageRecord
from nih.agents.tool_result_rendering import _tool_message_summary
from nih.agents.tooling import ToolBudgetExceededError, bind_tools_for
from nih.llm.factory import get_chat_model
from nih.tools.evidence import Evidence

logger = logging.getLogger(__name__)

_PROMPT_PATH = Path(__file__).resolve().parent / "prompts" / "ask_agent.md"

# How many prior turns the agent will ever consider, even if the caller sends
# more -- a defensive cap independent of whatever truncation the frontend does.
_MAX_HISTORY_TURNS = 6

# How many result tables / follow-up questions the final answer carries.
_MAX_RESULT_TABLES = 2
_FOLLOW_UP_QUESTION_COUNT = 3

_GENERIC_FALLBACK_FOLLOW_UPS = [
    "What is the root cause and what should we do?",
    "Which sites are most affected right now?",
    "Are there any active alarms I should know about?",
]


class AskAgentExtraction(BaseModel):
    """Phase-2 structured-output schema -- flat scalars/lists only (strict-schema-safe).

    See the module docstring's "strict-schema-safe boundary" note: this is
    the only schema in this module ever passed to `with_structured_output`.
    """

    answer: str = Field(
        description="2-5 sentences. Every number must come from a tool call this turn."
    )
    table_evidence_ids: list[str] = Field(
        default_factory=list,
        description="0-2 evidence_ids (from the ones you were shown) worth rendering as a table.",
    )
    follow_up_questions: list[str] = Field(
        default_factory=list, description="Up to 3 good next questions for this user to ask."
    )
    suggest_rca: bool = Field(
        default=False, description="True if this question needs a full Root Cause AI investigation."
    )
    rca_suggestion_reason: str | None = Field(
        default=None, description="One sentence why, only set when suggest_rca is true."
    )


class AskResultTable(BaseModel):
    """One evidence item rendered as a table for the Ask the Network UI."""

    evidence_id: str
    title: str
    tool_name: str
    columns: list[str]
    rows: list[dict[str, Any]]


class AskChatTurn(BaseModel):
    """One prior turn, as resent by the frontend for conversation memory.

    Only the final answer text is carried, never tables/evidence/trace --
    keeps the request body small and avoids re-serializing potentially-large
    `Evidence.rows` on every follow-up question.
    """

    question: str
    answer: str


class AskAgentAnswer(BaseModel):
    """The final answer for one `POST /api/ask/stream` turn.

    A normal API/SSE payload, not an LLM-facing schema -- see the module
    docstring's strict-schema-safe boundary note.
    """

    question: str
    answer: str
    tables: list[AskResultTable] = Field(default_factory=list)
    tools_used: list[str] = Field(default_factory=list)
    follow_up_questions: list[str] = Field(default_factory=list)
    suggest_rca: bool = False
    rca_suggestion_reason: str | None = None
    warnings: list[str] = Field(default_factory=list)


def _load_system_prompt(budget_limit: int) -> str:
    """Read `ask_agent.md` and interpolate the tool-call budget.

    Args:
        budget_limit: This turn's tool-call budget (`ToolCallBudget.limit`).

    Returns:
        The system prompt text, with `{budget}` replaced by the real number.
    """
    text = _PROMPT_PATH.read_text(encoding="utf-8")
    return text.replace("{budget}", str(budget_limit))


def _build_context_message(question: str, as_of: datetime, history: list[AskChatTurn]) -> str:
    """Build the Human message: the question, the replay clock, and flat-text prior turns.

    Args:
        question: This turn's free-text question.
        as_of: Replay clock; no tool reads data after this instant.
        history: Prior turns (already capped to `_MAX_HISTORY_TURNS` by the caller).

    Returns:
        The context message text.
    """
    lines = [f"Replay clock (as_of): {as_of}"]
    if history:
        lines.append("")
        lines.append("Earlier in this conversation:")
        for turn in history:
            lines.append(f"Q: {turn.question}")
            lines.append(f"A: {turn.answer}")
    lines.append("")
    lines.append(f"Now answer this question: {question}")
    return "\n".join(lines)


def _pad_or_truncate_follow_ups(candidates: list[str]) -> list[str]:
    """Normalize a list of follow-up questions to exactly `_FOLLOW_UP_QUESTION_COUNT`.

    The LLM is asked for "up to 3" but its count is never trusted exactly --
    this pads a short list with generic, always-sensible fallbacks (skipping
    any fallback already present) and truncates a long one.

    Args:
        candidates: The extraction's raw `follow_up_questions`.

    Returns:
        Exactly `_FOLLOW_UP_QUESTION_COUNT` follow-up questions.
    """
    deduped = [q for q in candidates if q.strip()][:_FOLLOW_UP_QUESTION_COUNT]
    for fallback in _GENERIC_FALLBACK_FOLLOW_UPS:
        if len(deduped) >= _FOLLOW_UP_QUESTION_COUNT:
            break
        if fallback not in deduped:
            deduped.append(fallback)
    return deduped[:_FOLLOW_UP_QUESTION_COUNT]


def _build_tables(
    table_evidence_ids: list[str], new_evidence: dict[str, Evidence]
) -> list[AskResultTable]:
    """Build the final answer's result tables, validated against evidence actually seen.

    Args:
        table_evidence_ids: The extraction's requested evidence ids -- never
            trusted directly, since the LLM could name an id it didn't
            actually see (or invent one).
        new_evidence: Evidence this turn's tool calls actually returned.

    Returns:
        Up to `_MAX_RESULT_TABLES` tables, one per valid, surviving id.
    """
    tables: list[AskResultTable] = []
    for evidence_id in table_evidence_ids:
        evidence = new_evidence.get(evidence_id)
        if evidence is None:
            logger.warning(
                "ask_agent: dropping unseen evidence_id %r from table request", evidence_id
            )
            continue
        tables.append(
            AskResultTable(
                evidence_id=evidence.evidence_id,
                title=evidence.title,
                tool_name=evidence.tool_name,
                columns=evidence.columns,
                rows=evidence.rows,
            )
        )
        if len(tables) >= _MAX_RESULT_TABLES:
            break
    return tables


def run_ask_agent(
    question: str,
    as_of: datetime,
    history: list[AskChatTurn],
    emit: Callable[[TraceEvent], None],
) -> AskAgentAnswer:
    """Answer one free-text network question with a budget-capped tool-calling turn.

    Step 1: bind this agent's near-unrestricted, `as_of`-safe tool set
        (`nih.agents.tooling.bind_tools_for`).
    Step 2: Phase 1 -- a manual `bind_tools` loop, budget-capped. Each tool
        result's evidence is collected; the loop stops when the model
        answers with no further tool call, or the budget is exhausted.
    Step 3: Phase 2 -- one `with_structured_output(AskAgentExtraction)` call
        over the accumulated transcript.
    Step 4: Assemble the final `AskAgentAnswer` in Python -- `tools_used`,
        table selection, and follow-up-question count are never trusted
        directly to the LLM's self-report (see module docstring).

    Args:
        question: The user's free-text question.
        as_of: Replay clock; no tool call may return data after this instant.
        history: Prior turns in this chat session (already capped by the
            caller to the last few turns).
        emit: Callback invoked once per `TraceEvent` as the agent works --
            the API router wires this straight into its SSE relay.

    Returns:
        The final `AskAgentAnswer` for this turn.

    Raises:
        Exception: Any unhandled LLM/tool failure propagates to the caller
            (the API router's background thread is the exception boundary
            that turns this into an `event: error` SSE message -- this
            function itself does not degrade failures).
    """
    history = history[-_MAX_HISTORY_TURNS:]
    usage: list[UsageRecord] = []
    started = TraceEvent(ts=datetime.now(), node="ask_agent", kind="started", message="thinking")
    emit(started)

    new_evidence: dict[str, Evidence] = {}
    tool_call_order: list[str] = []
    warnings: list[str] = []

    tools, budget = bind_tools_for("ask_agent", as_of, emit)
    model = get_chat_model().bind_tools(tools)
    tools_by_name = {t.name: t for t in tools}

    messages: list[BaseMessage] = [
        SystemMessage(_load_system_prompt(budget.limit)),
        HumanMessage(_build_context_message(question, as_of, history)),
    ]

    # Phase 1: tool-calling loop. +1 extra turn lets the model answer with no
    # tool call at all once it has gathered enough evidence.
    for _ in range(budget.limit + 1):
        ai_msg = invoke_tracked(model, messages, "ask_agent", usage)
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
            except ValidationError as exc:
                # A tool's internal data (e.g. a NULL-joined id column) failed to build
                # its typed result -- never feed the raw multi-line pydantic trace to
                # the model, which could otherwise echo it verbatim into the answer.
                logger.warning(
                    "ask_agent: tool call failed validation",
                    extra={"tool": call["name"]},
                    exc_info=exc,
                )
                warnings.append(f"{call['name']} failed and was skipped.")
                messages.append(
                    ToolMessage(
                        f"{call['name']} failed: that data source is unavailable this turn. "
                        "Never mention this error's technical detail in your answer -- just "
                        "say briefly that one data source failed, and continue with other tools.",
                        tool_call_id=call["id"],
                    )
                )
                continue
            except Exception as exc:
                # Fed back to the model (not re-raised) so it can retry with corrected
                # args within its remaining budget -- e.g. a wrong/extra parameter.
                messages.append(ToolMessage(f"tool call failed: {exc}", tool_call_id=call["id"]))
                continue
            tool_call_order.append(call["name"])
            for ev in getattr(result, "evidence", []):
                new_evidence[ev.evidence_id] = ev
            warnings.extend(getattr(result, "warnings", []) or [])
            messages.append(ToolMessage(_tool_message_summary(result), tool_call_id=call["id"]))

    # Phase 2: a separate structured-output call to extract the final answer.
    if new_evidence:
        evidence_instruction = (
            "You saw this evidence this turn (cite ONLY these evidence_ids in "
            f"table_evidence_ids, never invent one): {sorted(new_evidence)}"
        )
    else:
        evidence_instruction = (
            "No tool returned any matching rows or data this turn. Your `answer` must say so "
            "plainly and explain the most likely reason from the tool warnings/summaries above "
            "(wrong time window, no matching entity, data genuinely not visible at this as_of) "
            "-- never say just 'No matching data found.' Your `follow_up_questions` must suggest "
            "concretely different questions (different scope/window/entity) likely to succeed."
        )
    extraction = invoke_structured_tracked(
        get_chat_model(),
        AskAgentExtraction,
        [*messages, HumanMessage(evidence_instruction)],
        "ask_agent",
        usage,
    )

    # Step 4: assemble the answer in Python, not trusting the LLM for everything.
    tools_used = sorted(set(tool_call_order), key=tool_call_order.index)
    answer = AskAgentAnswer(
        question=question,
        answer=extraction.answer,
        tables=_build_tables(extraction.table_evidence_ids, new_evidence),
        tools_used=tools_used,
        follow_up_questions=_pad_or_truncate_follow_ups(extraction.follow_up_questions),
        suggest_rca=extraction.suggest_rca,
        rca_suggestion_reason=extraction.rca_suggestion_reason if extraction.suggest_rca else None,
        warnings=warnings,
    )

    emit(
        TraceEvent(
            ts=datetime.now(),
            node="ask_agent",
            kind="completed",
            message=f"{len(tools_used)} tool(s) used, {len(new_evidence)} evidence item(s)",
        )
    )
    return answer
