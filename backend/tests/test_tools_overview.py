"""Tests for nih.tools.overview (fixture-driven, DuckDB in-memory)."""

from __future__ import annotations

from datetime import datetime

import pandas as pd

import nih.tools.overview as overview_module
from nih.data.duckdb_backend import DuckDBBackend
from nih.tools.overview import get_kpi_history, get_kpi_summary, get_site_points, get_trend_series


def _mart_row(ts: datetime, site_id: str, **overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "site_id": site_id,
        "ts_local": ts,
        "ring_id": "R3",
        "latitude": 39.1,
        "longitude": -84.5,
        "sess_drop_rate_pct": 0.5,
        "csr_uplink_loss_pct": 0.01,
        "dl_volume_gb": 10.0,
        "alarm_count_critical": 0,
        "alarm_count_major": 0,
        "alarm_count_minor": 0,
        "alarm_count_warning": 0,
        "alarm_count_total": 0,
        "gap_flag": False,
    }
    base.update(overrides)
    return base


def test_get_site_points_flags_critical_alarm_as_critical() -> None:
    """A site with an active critical alarm reads as map-critical regardless of KPIs."""
    df = pd.DataFrame(
        [
            _mart_row(
                datetime(2026, 10, 30, 19, 0),
                "MKC021",
                alarm_count_critical=1,
                alarm_count_total=1,
            )
        ]
    )
    backend = DuckDBBackend.from_dataframes({"mart_network_health_15m": df})

    points = get_site_points(datetime(2026, 10, 30, 19, 15), backend=backend)

    assert len(points) == 1
    assert points[0].health == "critical"


def test_get_site_points_excludes_gap_rows() -> None:
    """A gap-flagged row is never read as a healthy (false-zero) reading."""
    df = pd.DataFrame([_mart_row(datetime(2026, 10, 30, 19, 0), "MKC021", gap_flag=True)])
    backend = DuckDBBackend.from_dataframes({"mart_network_health_15m": df})

    points = get_site_points(datetime(2026, 10, 30, 19, 15), backend=backend)

    assert points == []


def test_get_site_points_picks_latest_row_at_or_before_as_of() -> None:
    """A later row after as_of must never leak into the latest reading."""
    df = pd.DataFrame(
        [
            _mart_row(datetime(2026, 10, 30, 19, 0), "MKC021", csr_uplink_loss_pct=0.01),
            _mart_row(datetime(2026, 10, 30, 19, 15), "MKC021", csr_uplink_loss_pct=5.0),
        ]
    )
    backend = DuckDBBackend.from_dataframes({"mart_network_health_15m": df})

    points = get_site_points(datetime(2026, 10, 30, 19, 10), backend=backend)

    assert len(points) == 1
    assert points[0].loss_pct == 0.01


def test_get_trend_series_weights_average_by_volume() -> None:
    """Two sites' drop% average is traffic-weighted, not a naive mean."""
    ts = datetime(2026, 10, 30, 19, 0)
    df = pd.DataFrame(
        [
            _mart_row(ts, "MKC021", sess_drop_rate_pct=10.0, dl_volume_gb=90.0),
            _mart_row(ts, "MKC022", sess_drop_rate_pct=0.0, dl_volume_gb=10.0),
        ]
    )
    backend = DuckDBBackend.from_dataframes({"mart_network_health_15m": df})

    series = get_trend_series(datetime(2026, 10, 30, 19, 15), window_hours=1, backend=backend)

    assert len(series) == 1
    # Naive average would be 5.0; volume-weighted is 9.0 (90*10 / 100).
    assert series[0].avg_drop_pct == 9.0


def test_get_kpi_summary_counts_degraded_sites_and_carries_incident_counts() -> None:
    """Degraded-site count reflects derived health; incident counts pass through unchanged."""
    ts = datetime(2026, 10, 30, 19, 0)
    df = pd.DataFrame(
        [
            _mart_row(ts, "MKC021", alarm_count_critical=1, alarm_count_total=1),
            _mart_row(ts, "MKC022"),
        ]
    )
    backend = DuckDBBackend.from_dataframes({"mart_network_health_15m": df})

    summary = get_kpi_summary(
        datetime(2026, 10, 30, 19, 15), open_incidents=2, root_cause_groups=1, backend=backend
    )

    assert summary.total_sites == 2
    assert summary.degraded_sites == 1
    assert summary.open_incidents == 2
    assert summary.root_cause_groups == 1


def test_get_kpi_summary_empty_backend_degrades_gracefully() -> None:
    """No mart data at all still returns a usable summary, not a crash."""
    backend = DuckDBBackend.from_dataframes({})

    summary = get_kpi_summary(
        datetime(2026, 10, 30, 19, 15), open_incidents=0, root_cause_groups=0, backend=backend
    )

    assert summary.total_sites == 0
    assert summary.avg_drop_pct is None


def test_get_kpi_history_samples_a_7_point_sparkline_and_a_yesterday_baseline(monkeypatch) -> None:
    """7 hourly points (oldest first) plus one 24h-back baseline, per KPI.

    Detection itself (`detect_anomalies`/`group_incidents`) is stubbed out --
    it needs the full `pm_cell_15min`/`fact_transport_5m`/`fact_alarms` fixture
    set, already covered by `test_tools_detect.py` -- so this test isolates
    `get_kpi_history`'s own sampling/assembly logic instead of re-proving
    detection.
    """
    fake_incidents = [object(), object()]
    monkeypatch.setattr(overview_module, "detect_anomalies", lambda *_a, **_k: [])
    monkeypatch.setattr(overview_module, "group_incidents", lambda *_a, **_k: (fake_incidents, []))

    ts = datetime(2026, 10, 30, 19, 0)
    df = pd.DataFrame(
        [
            _mart_row(ts, "MKC021", alarm_count_critical=1, alarm_count_total=1),
            _mart_row(ts, "MKC022"),
        ]
    )
    backend = DuckDBBackend.from_dataframes({"mart_network_health_15m": df})

    history = get_kpi_history(datetime(2026, 10, 30, 19, 15), backend=backend)

    assert len(history.open_incidents_sparkline) == 7
    assert len(history.degraded_sites_sparkline) == 7
    assert history.open_incidents_sparkline[-1] == 2
    assert history.degraded_sites_sparkline[-1] == 1
    # The fixture's one mart row is at 30 Oct 19:00 -- strictly after the
    # "yesterday" sample point (29 Oct 19:15), so that snapshot sees no site
    # data at all (degraded_sites falls back to 0), while open_incidents still
    # reflects the stubbed detector, which isn't time-dependent here.
    assert history.yesterday_open_incidents == 2
    assert history.yesterday_degraded_sites == 0
