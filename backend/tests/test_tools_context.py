"""Tests for nih.tools.context (fixture-driven, DuckDB in-memory).

Where this sits in the flow:
    End-to-end tool-level tests for the event calendar (always visible),
    observed-weather gating, and power-status alarm lookup.
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd

from nih.data.duckdb_backend import DuckDBBackend
from nih.tools.context import get_events, get_power_status, get_weather_alerts
from nih.tools.evidence import TimeWindow


def test_get_events_is_always_visible_even_for_a_future_event() -> None:
    """The event calendar has no as_of row filter -- a future-dated event is still returned."""
    events = pd.DataFrame(
        [
            {
                "event_id": "EVT-1",
                "venue_id": "VEN-ARENA",
                "event_type": "Concert",
                "event_name": "Arena concert",
                "expected_attendance": 18000,
                "actual_attendance": None,
                "start_local": datetime(2026, 10, 30, 20, 0),
                "end_local": datetime(2026, 10, 30, 23, 0),
                "venue_name": "Arena",
                "site_id": "MKC021",
                "ring_id": "R3",
                "distance_km": 1.2,
                "weather_alert_during_event": False,
            }
        ]
    )
    backend = DuckDBBackend.from_dataframes({"fact_events_context": events})
    as_of = datetime(2026, 10, 30, 18, 0)  # before the event even starts
    window = TimeWindow(start=datetime(2026, 10, 30, 18, 0), end=datetime(2026, 10, 30, 23, 30))

    result = get_events(as_of, window=window, site_id="MKC021", backend=backend)

    assert result.evidence[0].rows[0]["event_id"] == "EVT-1"


def test_get_weather_alerts_requires_as_of_gating() -> None:
    """An alert hour after as_of is invisible even though it's within the window."""
    weather = pd.DataFrame(
        [
            {
                "weather_zone": "Z-CENTRAL",
                "ts_local": datetime(2026, 10, 30, 20, 0),
                "temp_f": 55.0,
                "precip_in": 0.1,
                "wind_mph": 20.0,
                "gust_mph": 35.0,
                "active_alert": "ThunderstormWatch",
            }
        ]
    )
    backend = DuckDBBackend.from_dataframes({"ctx_weather_hourly": weather})
    window = TimeWindow(start=datetime(2026, 10, 30, 18, 0), end=datetime(2026, 10, 30, 23, 0))

    result = get_weather_alerts(
        datetime(2026, 10, 30, 19, 15), window=window, weather_zone="Z-CENTRAL", backend=backend
    )

    assert result.evidence == []
    assert result.warnings


def test_get_power_status_reports_backup_and_active_power_alarm() -> None:
    """Returns the site's static power backup plus any active SITE_POWER alarm."""
    dim_site = pd.DataFrame([{"site_id": "MKC044", "power_backup": "battery"}])
    alarms = pd.DataFrame(
        [
            {
                "alarm_id": "A1",
                "event_time_utc": datetime(2026, 10, 30, 22, 0),
                "event_time_local": datetime(2026, 10, 30, 18, 0),
                "cleared_time_utc": None,
                "cleared_time_local": None,
                "received_time_utc": datetime(2026, 10, 30, 22, 5),
                "ne_type": "SITE_POWER",
                "site_id": "MKC044",
                "specific_problem": "Mains failure",
                "perceived_severity": "Major",
                "additional_text": None,
            }
        ]
    )
    backend = DuckDBBackend.from_dataframes({"dim_site": dim_site, "fact_alarms": alarms})

    result = get_power_status("MKC044", datetime(2026, 10, 30, 19, 15), backend=backend)

    assert result.evidence[0].rows[0]["power_backup"] == "battery"
    assert len(result.evidence) == 2
    assert result.evidence[1].rows[0]["specific_problem"] == "Mains failure"
