"""API tests for nih.api.routers.ask (scripted chat model, no real LLM)."""

from __future__ import annotations

from datetime import datetime

import pandas as pd
from fastapi.testclient import TestClient

from nih.api import main
from nih.api.deps import get_default_chat_model
from nih.tools import ask as ask_module
from nih.tools.ask import AskDecision
from nih.tools.evidence import ToolResult, make_evidence

client = TestClient(main.app)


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


def test_post_ask_returns_table_and_summary(scripted_chat_model, monkeypatch) -> None:
    """A valid router decision runs and the route surfaces its table + summary."""
    decision = AskDecision(
        query_id="Q01", params=[{"name": "build", "value": "7.5.0"}], reasoning="blast radius"
    )
    model = scripted_chat_model(structured_responses=[decision])
    monkeypatch.setattr(ask_module, "run_query_template", lambda *a, **k: _fake_result())
    main.app.dependency_overrides[get_default_chat_model] = lambda: model

    try:
        response = client.post(
            "/api/ask",
            json={"question": "Which other routers run 7.5.0?", "as_of": "2026-10-30T19:15:00"},
        )
    finally:
        main.app.dependency_overrides.clear()

    assert response.status_code == 200
    body = response.json()
    assert body["query_id"] == "Q01"
    assert body["rows"] == [{"node_id": "CSR-MKC021", "sw_build": "7.5.0"}]
