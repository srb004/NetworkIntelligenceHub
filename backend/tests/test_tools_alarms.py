"""Tests for nih.tools.alarms (fixture-driven, DuckDB in-memory).

Where this sits in the flow:
    End-to-end tool-level tests composing SQL fetch + the active-alarm filter
    + cleared-time masking (`get_active_alarms`), and grouped counting
    (`alarm_storm_summary`).
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import pytest

from nih.data.duckdb_backend import DuckDBBackend
from nih.tools.alarms import alarm_storm_summary, get_active_alarms, get_core_alarms


def _alarm_row(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "alarm_id": "A1",
        "event_time_utc": datetime(2026, 10, 30, 22, 0),
        "event_time_local": datetime(2026, 10, 30, 18, 0),
        "cleared_time_utc": None,
        "cleared_time_local": None,
        "received_time_utc": datetime(2026, 10, 30, 22, 5),
        "ne_type": "CSR",
        "ne_id": "CSR-MKC021",
        "site_id": "MKC021",
        "ring_id": "R3",
        "managed_object": "CSR-MKC021",
        "event_type": "communicationsAlarm",
        "probable_cause": "resourceAtOrNearingCapacity",
        "specific_problem": "Queue drop threshold",
        "perceived_severity": "Minor",
        "additional_text": None,
        "maintenance_flag": False,
        "ack_state": "unacknowledged",
        "correlated_ticket_id": None,
    }
    base.update(overrides)
    return base


def test_get_active_alarms_requires_exactly_one_scope() -> None:
    """Passing both or neither of site_ids/ring_id is a caller error."""
    backend = DuckDBBackend.from_dataframes({"fact_alarms": pd.DataFrame([_alarm_row()])})

    with pytest.raises(ValueError, match="exactly one"):
        get_active_alarms(datetime(2026, 10, 30, 19, 15), backend=backend)


def test_get_active_alarms_end_to_end_filters_and_masks() -> None:
    """A future-clearing alarm is active with its clear time hidden; a later-received one is absent.

    `as_of` is local (19:15 -> 23:15 UTC, the primary scenario's exact offset).
    """
    df = pd.DataFrame(
        [
            _alarm_row(
                alarm_id="A1",
                received_time_utc=datetime(2026, 10, 30, 22, 5),
                cleared_time_utc=datetime(2026, 10, 31, 1, 0),
            ),
            _alarm_row(
                alarm_id="A2",
                received_time_utc=datetime(2026, 10, 30, 23, 30),
            ),
        ]
    )
    backend = DuckDBBackend.from_dataframes({"fact_alarms": df})

    result = get_active_alarms(datetime(2026, 10, 30, 19, 15), ring_id="R3", backend=backend)

    rows = result.evidence[0].rows
    assert [r["alarm_id"] for r in rows] == ["A1"]
    assert rows[0]["cleared_time_utc"] is None


def test_get_core_alarms_returns_only_ne_type_core() -> None:
    """A CORE alarm (no site_id/ring_id) is returned; a scoped RAN_NODE alarm is excluded."""
    df = pd.DataFrame(
        [
            _alarm_row(
                alarm_id="A1",
                ne_type="CORE",
                ne_id="AMF-POOL1-02",
                site_id=None,
                ring_id=None,
                probable_cause="resourceAtOrNearingCapacity",
                specific_problem="Processing overload",
            ),
            _alarm_row(alarm_id="A2", ne_type="RAN_NODE"),
        ]
    )
    backend = DuckDBBackend.from_dataframes({"fact_alarms": df})

    result = get_core_alarms(datetime(2026, 10, 30, 19, 15), backend=backend)

    rows = result.evidence[0].rows
    assert [r["alarm_id"] for r in rows] == ["A1"]


def test_get_core_alarms_empty_when_none_active() -> None:
    """No active CORE alarm -> an empty result with a warning, not an error."""
    backend = DuckDBBackend.from_dataframes({"fact_alarms": pd.DataFrame([_alarm_row()])})

    result = get_core_alarms(datetime(2026, 10, 30, 19, 15), backend=backend)

    assert result.evidence == []
    assert result.warnings


def test_alarm_storm_summary_groups_by_type_severity_and_maintenance() -> None:
    """Counts group by (specific_problem, perceived_severity, maintenance_flag)."""
    df = pd.DataFrame(
        [
            _alarm_row(
                alarm_id="A1", specific_problem="Queue drop threshold", perceived_severity="Minor"
            ),
            _alarm_row(
                alarm_id="A2", specific_problem="Queue drop threshold", perceived_severity="Minor"
            ),
            _alarm_row(
                alarm_id="A3", specific_problem="Mains failure", perceived_severity="Critical"
            ),
        ]
    )
    backend = DuckDBBackend.from_dataframes({"fact_alarms": df})

    result = alarm_storm_summary(datetime(2026, 10, 30, 19, 15), ring_id="R3", backend=backend)

    rows = result.evidence[0].rows
    counts = {row["specific_problem"]: row["alarm_count"] for row in rows}
    assert counts["Queue drop threshold"] == 2
    assert counts["Mains failure"] == 1
