"""Tests for nih.agents.ask_agent.run_ask_agent: the Ask the Network agentic turn.

Where this sits in the flow:
    Exercises `run_ask_agent` end-to-end against a `ScriptedChatModel`
    (`backend/tests/conftest.py`) and a monkeypatched `compare_rings`
    `ToolSpec` (so no real data backend is needed) -- proves tool selection,
    `as_of` wiring, empty-result explanation, budget enforcement, and the
    Python-side table/follow-up/suggest_rca assembly rules documented in
    `nih.agents.ask_agent`'s module docstring.
"""

from __future__ import annotations

from datetime import datetime

from langchain_core.messages import AIMessage

from nih.agents import ask_agent as ask_agent_module
from nih.agents.ask_agent import AskAgentExtraction, run_ask_agent
from nih.agents.state import TraceEvent
from nih.tools.evidence import Evidence, ToolResult, empty_result_with_warning
from nih.tools.registry import ToolSpec, get_tool

AS_OF = datetime(2026, 10, 30, 19, 15)


def _tool_call_message(args: dict[str, object], call_id: str = "call-1") -> AIMessage:
    """An AIMessage requesting one `compare_rings` tool call."""
    return AIMessage(
        content="", tool_calls=[{"name": "compare_rings", "args": args, "id": call_id}]
    )


def _stop_message() -> AIMessage:
    """An AIMessage with no tool call -- ends the Phase-1 loop."""
    return AIMessage(content="done")


def _fake_evidence(evidence_id: str = "compare_rings:R1:2026-10-30T19:15:00") -> Evidence:
    return Evidence(
        evidence_id=evidence_id,
        tool_name="compare_rings",
        title="R1 vs R2 transport loss",
        summary="R1 mean loss 2.9% vs R2 0.01% at comparable utilisation.",
        rows=[{"ring_id": "R1", "loss_pct": 2.9}],
        row_count=1,
        columns=["ring_id", "loss_pct"],
        source_tables=["fact_transport_5m"],
        as_of=AS_OF,
        generated_at=AS_OF,
    )


def _patch_compare_rings(monkeypatch, handler) -> None:
    """Swap `compare_rings`'s handler for `handler`, keeping its real args schema.

    Every other allow-listed tool still resolves via the real registry --
    only `compare_rings` (the one tool these tests script calls to) is
    replaced, so `bind_tools_for("ask_agent", ...)` still builds its full,
    real tool set without touching a live data backend.
    """
    real_spec = get_tool("compare_rings")
    fake_spec = ToolSpec(
        name=real_spec.name,
        description=real_spec.description,
        args_model=real_spec.args_model,
        handler=handler,
    )

    def patched_get_tool(name: str) -> ToolSpec:
        return fake_spec if name == "compare_rings" else get_tool(name)

    monkeypatch.setattr("nih.agents.tooling.get_tool", patched_get_tool)


def _patch_chat_model(monkeypatch, model: object) -> None:
    monkeypatch.setattr(ask_agent_module, "get_chat_model", lambda: model)


def test_tool_selection_and_as_of_wiring(monkeypatch, scripted_chat_model) -> None:
    """A scripted tool call reaches the real compare_rings schema with the bound as_of."""
    captured: list[dict[str, object]] = []

    def fake_handler(
        *, ring_a: str, ring_b: str, as_of: datetime, window=None, util_band_pp=10.0, backend=None
    ) -> ToolResult:
        captured.append({"ring_a": ring_a, "ring_b": ring_b, "as_of": as_of})
        return ToolResult(evidence=[_fake_evidence()], warnings=[])

    _patch_compare_rings(monkeypatch, fake_handler)
    model = scripted_chat_model(
        responses=[_tool_call_message({"ring_a": "R1", "ring_b": "R2"}), _stop_message()],
        structured_responses=[
            AskAgentExtraction(
                answer="R1 loses 2.9% vs R2's 0.01% at comparable load.",
                table_evidence_ids=[_fake_evidence().evidence_id],
                follow_up_questions=["Why is R1 different?", "Is there a related change?"],
            )
        ],
    )
    _patch_chat_model(monkeypatch, model)

    answer = run_ask_agent("Compare transport loss on R1 and R2", AS_OF, [], emit=lambda _e: None)

    assert captured == [{"ring_a": "R1", "ring_b": "R2", "as_of": AS_OF}]
    assert answer.tools_used == ["compare_rings"]
    assert "2.9%" in answer.answer


def test_malformed_tool_call_degrades_without_crashing(monkeypatch, scripted_chat_model) -> None:
    """A tool call failing pydantic validation (e.g. smuggling `as_of`) is fed back, not fatal."""
    captured: list[dict[str, object]] = []

    def fake_handler(*, ring_a: str, ring_b: str, as_of: datetime, **_kwargs: object) -> ToolResult:
        captured.append({"ring_a": ring_a, "ring_b": ring_b, "as_of": as_of})
        return ToolResult(evidence=[_fake_evidence()], warnings=[])

    _patch_compare_rings(monkeypatch, fake_handler)
    model = scripted_chat_model(
        # First call smuggles `as_of` -- rejected by the stripped, extra="forbid" schema.
        responses=[
            _tool_call_message({"ring_a": "R9", "ring_b": "R8", "as_of": "2099-01-01T00:00:00"}),
            _tool_call_message({"ring_a": "R2", "ring_b": "R1"}),
            _stop_message(),
        ],
        structured_responses=[AskAgentExtraction(answer="R2 vs R1 compared successfully.")],
    )
    _patch_chat_model(monkeypatch, model)

    answer = run_ask_agent("compare R1 and R2", AS_OF, [], emit=lambda _e: None)

    # The smuggled-as_of call never reached the handler; only the valid retry did,
    # and it saw the real bound as_of, never the LLM-supplied one.
    assert captured == [{"ring_a": "R2", "ring_b": "R1", "as_of": AS_OF}]
    assert answer.answer == "R2 vs R1 compared successfully."


def test_empty_result_is_explained_and_warnings_surface(monkeypatch, scripted_chat_model) -> None:
    """An empty tool result's warning text is surfaced, never a bare 'No matching data found.'"""

    def fake_handler(*, ring_a: str, ring_b: str, as_of: datetime, **_kwargs: object) -> ToolResult:
        return empty_result_with_warning("no transport data for R9 before 19:15 today")

    _patch_compare_rings(monkeypatch, fake_handler)
    model = scripted_chat_model(
        responses=[_tool_call_message({"ring_a": "R9", "ring_b": "R8"}), _stop_message()],
        structured_responses=[
            AskAgentExtraction(
                answer=(
                    "No transport data exists for R9 before 19:15 today, so I can't compare "
                    "it yet -- try a later time or a different ring."
                ),
                follow_up_questions=["Compare R1 and R2 instead?"],
            )
        ],
    )
    _patch_chat_model(monkeypatch, model)

    answer = run_ask_agent("compare R9 and R8", AS_OF, [], emit=lambda _e: None)

    assert answer.answer != "No matching data found."
    assert answer.warnings == ["no transport data for R9 before 19:15 today"]


def test_budget_enforcement_stops_the_loop(monkeypatch, scripted_chat_model) -> None:
    """More tool-calling turns than the budget allows stops at budget.limit successful calls."""
    captured: list[dict[str, object]] = []

    def fake_handler(*, ring_a: str, ring_b: str, as_of: datetime, **_kwargs: object) -> ToolResult:
        captured.append({"ring_a": ring_a})
        return ToolResult(evidence=[], warnings=[])

    _patch_compare_rings(monkeypatch, fake_handler)
    # 7 tool-calling turns: the loop runs budget.limit + 1 = 7 iterations total,
    # so only 6 (the budget) ever reach the handler -- the 7th is rejected and
    # fed back as a ToolMessage, never raised past run_ask_agent.
    responses = [_tool_call_message({"ring_a": f"R{i}", "ring_b": "R0"}) for i in range(7)]
    model = scripted_chat_model(
        responses=responses,
        structured_responses=[AskAgentExtraction(answer="Budget exhausted before a full answer.")],
    )
    _patch_chat_model(monkeypatch, model)

    answer = run_ask_agent("spam compare_rings", AS_OF, [], emit=lambda _e: None)

    assert len(captured) == 6
    assert answer.answer == "Budget exhausted before a full answer."


def test_table_assembly_drops_unseen_evidence_ids(monkeypatch, scripted_chat_model) -> None:
    """A table_evidence_id the agent never actually saw this turn is dropped, not trusted."""
    evidence = _fake_evidence()

    def fake_handler(*, ring_a: str, ring_b: str, as_of: datetime, **_kwargs: object) -> ToolResult:
        return ToolResult(evidence=[evidence], warnings=[])

    _patch_compare_rings(monkeypatch, fake_handler)
    model = scripted_chat_model(
        responses=[_tool_call_message({"ring_a": "R1", "ring_b": "R2"}), _stop_message()],
        structured_responses=[
            AskAgentExtraction(
                answer="R1 loses more than R2.",
                table_evidence_ids=[evidence.evidence_id, "bogus:never-seen:2026-10-30T19:15:00"],
            )
        ],
    )
    _patch_chat_model(monkeypatch, model)

    answer = run_ask_agent("compare R1 and R2", AS_OF, [], emit=lambda _e: None)

    assert [t.evidence_id for t in answer.tables] == [evidence.evidence_id]


def test_follow_up_questions_always_exactly_three(monkeypatch, scripted_chat_model) -> None:
    """Follow-up questions are padded or truncated to exactly 3, regardless of the LLM's count."""

    def fake_handler(*, ring_a: str, ring_b: str, as_of: datetime, **_kwargs: object) -> ToolResult:
        return ToolResult(evidence=[], warnings=[])

    for follow_ups, expected_len in [([], 3), (["only one"], 3), (["a", "b", "c", "d", "e"], 3)]:
        _patch_compare_rings(monkeypatch, fake_handler)
        model = scripted_chat_model(
            responses=[_stop_message()],
            structured_responses=[
                AskAgentExtraction(answer="short answer", follow_up_questions=follow_ups)
            ],
        )
        _patch_chat_model(monkeypatch, model)

        answer = run_ask_agent("any question", AS_OF, [], emit=lambda _e: None)

        assert len(answer.follow_up_questions) == expected_len
        if follow_ups:
            assert answer.follow_up_questions[: len(follow_ups[:3])] == follow_ups[:3]


def test_suggest_rca_passes_through_only_when_true(monkeypatch, scripted_chat_model) -> None:
    """suggest_rca/rca_suggestion_reason pass through unchanged, reason cleared when false."""

    def fake_handler(*, ring_a: str, ring_b: str, as_of: datetime, **_kwargs: object) -> ToolResult:
        return ToolResult(evidence=[], warnings=[])

    _patch_compare_rings(monkeypatch, fake_handler)
    model = scripted_chat_model(
        responses=[_stop_message()],
        structured_responses=[
            AskAgentExtraction(
                answer="Riverside East shows an abnormal drop-rate signal.",
                suggest_rca=True,
                rca_suggestion_reason="This needs a full multi-domain investigation.",
            )
        ],
    )
    _patch_chat_model(monkeypatch, model)

    answer = run_ask_agent("why is Riverside East degrading?", AS_OF, [], emit=lambda _e: None)

    assert answer.suggest_rca is True
    assert answer.rca_suggestion_reason == "This needs a full multi-domain investigation."


def test_started_and_completed_trace_events_are_emitted(monkeypatch, scripted_chat_model) -> None:
    """`run_ask_agent` emits its own started/completed TraceEvents via the `emit` callback."""

    def fake_handler(*, ring_a: str, ring_b: str, as_of: datetime, **_kwargs: object) -> ToolResult:
        return ToolResult(evidence=[], warnings=[])

    _patch_compare_rings(monkeypatch, fake_handler)
    model = scripted_chat_model(
        responses=[_stop_message()], structured_responses=[AskAgentExtraction(answer="ok")]
    )
    _patch_chat_model(monkeypatch, model)
    events: list[TraceEvent] = []

    run_ask_agent("any question", AS_OF, [], emit=events.append)

    kinds = [e.kind for e in events]
    assert kinds[0] == "started"
    assert kinds[-1] == "completed"
    assert all(e.node == "ask_agent" for e in events)
