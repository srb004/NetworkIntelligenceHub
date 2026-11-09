"""Tests proving a specialist's trace events are emitted, and in the right order."""

from __future__ import annotations

from datetime import datetime
from typing import cast

import pandas as pd
import pytest
from langchain_core.messages import AIMessage

from nih.agents.nodes._specialist_base import SpecialistFindings
from nih.agents.nodes.ran_agent import ran_agent
from nih.agents.state import InvestigationState, RequestContext, TraceEvent
from nih.data.duckdb_backend import DuckDBBackend

AS_OF = datetime(2026, 10, 30, 19, 15)

# Columns nih.tools.alarms.get_active_alarms/asof.alarms_filter need present,
# even with zero rows, for the DuckDB round-trip not to error on an unknown
# column reference.
_FACT_ALARMS_COLUMNS: dict[str, str] = {
    "alarm_id": "object",
    "event_time_utc": "datetime64[ns]",
    "event_time_local": "datetime64[ns]",
    "received_time_utc": "datetime64[ns]",
    "cleared_time_utc": "datetime64[ns]",
    "cleared_time_local": "datetime64[ns]",
    "ne_type": "object",
    "ne_id": "object",
    "site_id": "object",
    "ring_id": "object",
    "managed_object": "object",
    "event_type": "object",
    "probable_cause": "object",
    "specific_problem": "object",
    "perceived_severity": "object",
    "additional_text": "object",
    "maintenance_flag": "object",
    "ack_state": "object",
    "correlated_ticket_id": "object",
}


def test_specialist_trace_events_are_ordered_started_tool_call_result_completed(
    monkeypatch: pytest.MonkeyPatch, scripted_chat_model: type
) -> None:
    columns = {col: pd.Series(dtype=dtype) for col, dtype in _FACT_ALARMS_COLUMNS.items()}
    empty_alarms = pd.DataFrame(columns)
    fixture_backend = DuckDBBackend.from_dataframes({"fact_alarms": empty_alarms})
    monkeypatch.setattr("nih.tools.alarms.get_backend", lambda settings=None: fixture_backend)

    tool_call = AIMessage(
        content="",
        tool_calls=[{"name": "get_active_alarms", "args": {"ring_id": "R3"}, "id": "call-1"}],
    )
    stop = AIMessage(content="no more tool calls")
    model = scripted_chat_model(
        responses=[tool_call, stop], structured_responses=[SpecialistFindings(findings=[])]
    )
    monkeypatch.setattr(
        "nih.agents.nodes._specialist_base.get_chat_model", lambda settings=None: model
    )

    state = InvestigationState(
        request=RequestContext(question="are there alarms on R3?", as_of=AS_OF)
    )
    result = ran_agent(state)

    trace = cast(list[TraceEvent], result["trace"])
    kinds = [e.kind for e in trace]
    assert kinds[0] == "started"
    assert kinds[-1] == "completed"
    assert "tool_call" in kinds
    assert "tool_result" in kinds
    assert kinds.index("tool_call") < kinds.index("tool_result")
    assert kinds.index("tool_result") < kinds.index("completed")
