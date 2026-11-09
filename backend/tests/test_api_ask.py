"""API tests for nih.api.routers.ask: SSE stream (no real LLM/agent)."""

from __future__ import annotations

import json
from datetime import datetime

from fastapi.testclient import TestClient

from nih.agents.ask_agent import AskAgentAnswer, AskChatTurn
from nih.agents.state import TraceEvent
from nih.api import main
from nih.api.routers import ask as ask_module

client = TestClient(main.app)


def _fake_answer() -> AskAgentAnswer:
    return AskAgentAnswer(
        question="which sites are on battery?",
        answer="Two sites are currently running on battery power.",
        tools_used=["get_power_status"],
        follow_up_questions=["q1", "q2", "q3"],
    )


def test_stream_ask_forwards_trace_then_answer(monkeypatch) -> None:
    """A fake agent's emitted trace events become `trace` SSE messages, ending in one `answer`."""
    captured_history: list[list[AskChatTurn]] = []

    def _fake_run_ask_agent(question, as_of, history, emit):
        del question, as_of
        captured_history.append(history)
        emit(
            TraceEvent(
                ts=datetime(2026, 10, 30, 19, 15, 1),
                node="ask_agent",
                kind="tool_call",
                message="get_power_status(...)",
            )
        )
        return _fake_answer()

    monkeypatch.setattr(ask_module, "run_ask_agent", _fake_run_ask_agent)

    with client.stream(
        "POST",
        "/api/ask/stream",
        json={"question": "which sites are on battery?", "as_of": "2026-10-30T19:15:00"},
    ) as response:
        assert response.status_code == 200
        events = [line for line in response.iter_lines() if line]

    assert any(line == "event: trace" for line in events)
    assert any(line == "event: answer" for line in events)
    answer_data_line = events[events.index("event: answer") + 1]
    payload = json.loads(answer_data_line.removeprefix("data: "))
    assert payload["answer"] == _fake_answer().answer


def test_stream_ask_surfaces_agent_failure_as_error_event(monkeypatch) -> None:
    """An agent exception becomes one `event: error` SSE message, never a 500."""

    def _broken_run_ask_agent(question, as_of, history, emit):
        del question, as_of, history, emit
        raise RuntimeError("boom")

    monkeypatch.setattr(ask_module, "run_ask_agent", _broken_run_ask_agent)

    with client.stream(
        "POST",
        "/api/ask/stream",
        json={"question": "why?", "as_of": "2026-10-30T19:15:00"},
    ) as response:
        assert response.status_code == 200
        events = [line for line in response.iter_lines() if line]

    assert any(line == "event: error" for line in events)


def test_stream_ask_caps_history_to_last_six_turns(monkeypatch) -> None:
    """The route handler never forwards more than the last 6 history turns."""
    captured_history: list[list[AskChatTurn]] = []

    def _fake_run_ask_agent(question, as_of, history, emit):
        del question, as_of, emit
        captured_history.append(history)
        return _fake_answer()

    monkeypatch.setattr(ask_module, "run_ask_agent", _fake_run_ask_agent)

    ten_turns = [{"question": f"q{i}", "answer": f"a{i}"} for i in range(10)]
    with client.stream(
        "POST",
        "/api/ask/stream",
        json={"question": "why?", "as_of": "2026-10-30T19:15:00", "history": ten_turns},
    ) as response:
        assert response.status_code == 200
        for _ in response.iter_lines():
            pass

    assert len(captured_history[0]) == 6
    assert captured_history[0][0].question == "q4"
    assert captured_history[0][-1].question == "q9"
