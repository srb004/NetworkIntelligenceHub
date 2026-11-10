"""API tests for nih.api.routers.rca: SSE stream, cached replay, save (no real LLM/graph)."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

from fastapi.testclient import TestClient

from nih.agents.state import InvestigationState, RequestContext, TraceEvent
from nih.api import main
from nih.api.routers import rca as rca_module

client = TestClient(main.app)


class _FakeCompiledGraph:
    """A `build_graph()` double that replays a fixed `(mode, chunk)` sequence."""

    def __init__(self, events: list[tuple[str, dict[str, object]]]) -> None:
        self._events = events

    def stream(self, _initial_state: object, stream_mode: list[str]) -> Iterator[tuple[str, dict]]:
        del stream_mode
        yield from self._events


def _fake_final_state() -> dict[str, object]:
    state = InvestigationState(
        request=RequestContext(question="why?", as_of=datetime(2026, 10, 30, 19, 15)),
        trace=[
            TraceEvent(
                ts=datetime(2026, 10, 30, 19, 15, 1),
                node="supervisor",
                kind="started",
                message="triage started",
            )
        ],
    )
    return state.model_dump(mode="json")


def test_stream_rca_forwards_trace_then_report(monkeypatch) -> None:
    """A fake graph's custom events become `trace` SSE messages, ending in one `report`."""
    trace_event = {
        "ts": "2026-10-30T19:15:01",
        "node": "supervisor",
        "kind": "started",
        "message": "triage started",
        "evidence_ids": [],
    }
    monkeypatch.setattr(
        rca_module,
        "build_graph",
        lambda: _FakeCompiledGraph([("custom", trace_event), ("values", _fake_final_state())]),
    )

    with client.stream(
        "POST",
        "/api/rca/stream",
        json={"question": "why?", "as_of": "2026-10-30T19:15:00"},
    ) as response:
        assert response.status_code == 200
        events = [line for line in response.iter_lines() if line]

    assert any(line == "event: trace" for line in events)
    assert any(line == "event: report" for line in events)


def test_stream_rca_surfaces_graph_failure_as_error_event(monkeypatch) -> None:
    """A graph exception becomes one `event: error` SSE message, never a 500."""

    class _BrokenGraph:
        def stream(self, *_args: object, **_kwargs: object) -> Iterator[tuple[str, dict]]:
            raise RuntimeError("boom")
            yield  # pragma: no cover - makes this a generator

    monkeypatch.setattr(rca_module, "build_graph", lambda: _BrokenGraph())

    with client.stream(
        "POST",
        "/api/rca/stream",
        json={"question": "why?", "as_of": "2026-10-30T19:15:00"},
    ) as response:
        assert response.status_code == 200
        events = [line for line in response.iter_lines() if line]

    assert any(line == "event: error" for line in events)


def test_cached_rca_replays_saved_run(monkeypatch, tmp_path: Path) -> None:
    """A saved run's trace events replay, ending in the saved report."""
    monkeypatch.setattr(rca_module, "_RUNS_DIR", tmp_path)
    state = InvestigationState(
        request=RequestContext(question="why?", as_of=datetime(2026, 10, 30, 19, 15)),
        trace=[
            TraceEvent(
                ts=datetime(2026, 10, 30, 19, 15, 0),
                node="supervisor",
                kind="started",
                message="go",
            ),
            TraceEvent(
                ts=datetime(2026, 10, 30, 19, 15, 1),
                node="supervisor",
                kind="completed",
                message="done",
            ),
        ],
    )
    (tmp_path / "demo.json").write_text(json.dumps(state.model_dump(mode="json")), encoding="utf-8")

    with client.stream("GET", "/api/rca/cached/demo") as response:
        assert response.status_code == 200
        events = [line for line in response.iter_lines() if line]

    assert events.count("event: trace") == 2
    assert events[-2] == "event: report"


def test_cached_rca_missing_name_is_404(monkeypatch, tmp_path: Path) -> None:
    """An unknown saved-run name is a clean 404, not a crash."""
    monkeypatch.setattr(rca_module, "_RUNS_DIR", tmp_path)

    response = client.get("/api/rca/cached/does-not-exist")

    assert response.status_code == 404


def test_save_last_run_without_a_prior_stream_is_409(monkeypatch) -> None:
    """Saving before any `/stream` run completed is a clean 409, not a crash."""
    monkeypatch.setattr(rca_module, "_last_completed_run", None)

    response = client.post("/api/rca/save", json={"name": "sample-run"})

    assert response.status_code == 409


def test_save_last_run_writes_the_file(monkeypatch, tmp_path: Path) -> None:
    """Saving after a completed run writes data/runs/<name>.json."""
    monkeypatch.setattr(rca_module, "_RUNS_DIR", tmp_path)
    state = InvestigationState(
        request=RequestContext(question="why?", as_of=datetime(2026, 10, 30, 19, 15))
    )
    monkeypatch.setattr(rca_module, "_last_completed_run", state)

    response = client.post("/api/rca/save", json={"name": "sample-run"})

    assert response.status_code == 200
    assert (tmp_path / "sample-run.json").exists()
