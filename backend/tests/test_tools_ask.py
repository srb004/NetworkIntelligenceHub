"""Tests for nih.tools.ask (scripted chat model, no real LLM/network)."""

from __future__ import annotations

from datetime import datetime

import pandas as pd

from nih.tools import ask as ask_module
from nih.tools.ask import AskDecision, answer_question
from nih.tools.evidence import ToolResult, make_evidence


def _fake_result() -> ToolResult:
    df = pd.DataFrame([{"node_id": "CSR-MKC021", "sw_build": "7.5.0"}])
    evidence = make_evidence(
        evidence_id="Q01:7.5.0",
        tool_name="run_query_template",
        title="CSRs on build 7.5.0",
        summary="1 CSR found on build 7.5.0.",
        df=df,
        source_tables=["inventory_sw_history"],
        as_of=datetime(2026, 10, 30, 19, 15),
        query_id="Q01",
    )
    return ToolResult(evidence=[evidence])


def test_answer_question_runs_the_chosen_template(scripted_chat_model, monkeypatch) -> None:
    """A valid router decision runs its template and shapes a table + summary."""
    decision = AskDecision(
        query_id="Q01", params=[{"name": "build", "value": "7.5.0"}], reasoning="blast radius"
    )
    model = scripted_chat_model(structured_responses=[decision])
    monkeypatch.setattr(ask_module, "run_query_template", lambda *a, **k: _fake_result())

    answer = answer_question(
        "Which other routers run 7.5.0?", datetime(2026, 10, 30, 19, 15), model
    )

    assert answer.query_id == "Q01"
    assert answer.rows == [{"node_id": "CSR-MKC021", "sw_build": "7.5.0"}]
    assert "1 CSR" in answer.summary


def test_answer_question_degrades_on_invalid_template_choice(
    scripted_chat_model, monkeypatch
) -> None:
    """An invalid template/param choice returns a warning-only answer, never raises."""
    decision = AskDecision(query_id="Q99", params=[], reasoning="bad guess")
    model = scripted_chat_model(structured_responses=[decision])

    def _raise(*_args: object, **_kwargs: object) -> ToolResult:
        raise KeyError("Q99")

    monkeypatch.setattr(ask_module, "run_query_template", _raise)

    answer = answer_question("nonsense question", datetime(2026, 10, 30, 19, 15), model)

    assert answer.rows == []
    assert answer.warnings
