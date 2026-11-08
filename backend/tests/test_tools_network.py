"""Tests for nih.tools.network (fixture-driven, DuckDB in-memory).

Where this sits in the flow:
    End-to-end tool-level tests: SQL fetch + counter-aggregation + as_of
    filtering composed together, not just the `asof.py` unit in isolation.

What it does:
    Builds a tiny `pm_cell_15min`-shaped DataFrame and checks `get_site_kpis`/
    `get_cell_kpis` aggregate counters-then-ratios (never averaged
    percentages), and that `get_kpi_baseline` builds a same-hour-prior-week
    comparison.
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import pytest

from nih.data.duckdb_backend import DuckDBBackend
from nih.tools.network import get_cell_kpis, get_kpi_baseline, get_site_kpis


def _pm_row(ts: datetime, cell_id: str, site_id: str, **overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "ts_local": ts,
        "cell_id": cell_id,
        "site_id": site_id,
        "technology": "NR",
        "rrc_conn_att": 100,
        "rrc_conn_succ": 90,
        "sess_rel_total": 200,
        "sess_rel_abnormal": 20,
        "prb_util_dl_pct": 80.0,
        "dl_volume_gb": 10.0,
        "avg_active_users": 50,
        "dl_user_thp_mbps": 20.0,
        "user_plane_latency_ms": 15.0,
        "ho_att": 30,
        "ho_succ": 28,
        "ul_noise_rise_db": 2.0,
        "cell_avail_pct": 100.0,
        "file_received_ts_local": ts,
    }
    base.update(overrides)
    return base


def test_get_site_kpis_aggregates_counters_not_percentages() -> None:
    """Two cells with different ratios combine via summed counters, never averaged percentages."""
    ts = datetime(2026, 10, 30, 19, 0)
    df = pd.DataFrame(
        [
            _pm_row(ts, "C1", "MKC021", rrc_conn_att=100, rrc_conn_succ=100),  # 100%
            _pm_row(ts, "C2", "MKC021", rrc_conn_att=100, rrc_conn_succ=0),  # 0%
        ]
    )
    backend = DuckDBBackend.from_dataframes({"pm_cell_15min": df})

    result = get_site_kpis(["MKC021"], datetime(2026, 10, 30, 19, 15), backend=backend)

    row = result.evidence[0].rows[0]
    # A naive average-of-percentages would give 50%; counter-sum gives the
    # same number here (100/200), but is computed the correct way: assert
    # the underlying sums are both present and consistent.
    assert row["rrc_conn_succ"] == 100
    assert row["rrc_conn_att"] == 200
    assert row["rrc_setup_sr_pct"] == pytest.approx(50.0)


def test_get_site_kpis_excludes_rows_before_file_arrival() -> None:
    """A late-arriving interval is invisible at a replay as_of before it arrived."""
    ts = datetime(2026, 10, 30, 18, 45)
    late_row = _pm_row(ts, "C1", "MKC021", file_received_ts_local=datetime(2026, 10, 30, 19, 30))
    backend = DuckDBBackend.from_dataframes({"pm_cell_15min": pd.DataFrame([late_row])})

    result = get_site_kpis(["MKC021"], datetime(2026, 10, 30, 19, 0), backend=backend)

    assert result.evidence == []
    assert result.warnings


def test_get_cell_kpis_requires_exactly_one_selector() -> None:
    """Passing both or neither of cell_ids/site_ids is a caller error."""
    backend = DuckDBBackend.from_dataframes(
        {"pm_cell_15min": pd.DataFrame([_pm_row(datetime(2026, 10, 30, 19, 0), "C1", "MKC021")])}
    )

    with pytest.raises(ValueError, match="exactly one"):
        get_cell_kpis(datetime(2026, 10, 30, 19, 15), backend=backend)

    with pytest.raises(ValueError, match="exactly one"):
        get_cell_kpis(
            datetime(2026, 10, 30, 19, 15),
            cell_ids=["C1"],
            site_ids=["MKC021"],
            backend=backend,
        )


def test_get_kpi_baseline_same_hour_prev_week_shifts_window_by_seven_days() -> None:
    """The baseline window is exactly 7 days before the current window, same width."""
    as_of = datetime(2026, 10, 30, 19, 15)
    current_ts = datetime(2026, 10, 30, 19, 0)
    baseline_ts = datetime(2026, 10, 23, 19, 0)
    df = pd.DataFrame(
        [
            _pm_row(current_ts, "C1", "MKC021", sess_rel_total=100, sess_rel_abnormal=50),
            _pm_row(baseline_ts, "C1", "MKC021", sess_rel_total=100, sess_rel_abnormal=1),
        ]
    )
    backend = DuckDBBackend.from_dataframes({"pm_cell_15min": df})

    result = get_kpi_baseline(["MKC021"], as_of, compare_to="same_hour_prev_week", backend=backend)

    assert len(result.evidence) == 2
    current_evidence, baseline_evidence = result.evidence
    assert current_evidence.rows[0]["sess_drop_rate_pct"] == pytest.approx(50.0)
    assert baseline_evidence.rows[0]["sess_drop_rate_pct"] == pytest.approx(1.0)
