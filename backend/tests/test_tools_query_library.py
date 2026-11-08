"""Tests for nih.tools.query_library (fixture-driven, DuckDB in-memory).

Where this sits in the flow:
    One smoke test per approved Q01-Q20 template, proving it runs end to end
    (param validation -> as_of/IN token resolution -> table-name resolution
    -> read-only query -> optional masking -> Evidence), plus a dedicated
    group of tests for the generic param-validation behaviour every template
    shares.
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import pytest

from nih.config.constants import (
    Q15_HISTORICAL_UTIL_THRESHOLD_PCT,
    SLEEPING_CELL_VOLUME_RATIO,
)
from nih.data.duckdb_backend import DuckDBBackend
from nih.tools.query_library import _load_templates, list_query_templates, run_query_template

AS_OF = datetime(2026, 10, 30, 19, 15)


def test_q01_build_footprint() -> None:
    nodes = pd.DataFrame(
        [{"node_id": "CSR-MKC021", "node_type": "CSR", "site_id": "MKC021", "ring_id": "R3"}]
    )
    hist = pd.DataFrame(
        [
            {
                "node_id": "CSR-MKC021",
                "sw_build": "7.5.0",
                "change_id": "CHG-1",
                "effective_from_local": datetime(2026, 10, 27, 2, 0),
                "effective_to_local": None,
            }
        ]
    )
    backend = DuckDBBackend.from_dataframes(
        {"inventory_sw_history": hist, "inventory_transport_nodes": nodes}
    )
    result = run_query_template("Q01", {"build": "7.5.0"}, AS_OF, backend=backend)
    assert result.evidence[0].rows[0]["node_id"] == "CSR-MKC021"
    assert result.evidence[0].query_id == "Q01"


def test_q02_recent_changes_masks_future_end() -> None:
    changes = pd.DataFrame(
        [
            {
                "change_id": "CHG-1",
                "target_type": "CSR",
                "target_id": "CSR-MKC021",
                "site_id": "MKC021",
                "ring_id": "R3",
                "change_type": "software",
                "domain": "Transport",
                "summary": "rollout",
                "risk": 2,
                "status": "Completed",
                "implementer_group": "x",
                "mop_doc_id": None,
                "rollback_plan": "revert",
                "planned_start_local": datetime(2026, 10, 27, 1, 0),
                "planned_end_local": datetime(2026, 10, 27, 3, 0),
                "actual_start_local": datetime(2026, 10, 27, 2, 0),
                "actual_end_local": datetime(2026, 10, 31, 2, 0),
            }
        ]
    )
    backend = DuckDBBackend.from_dataframes({"fact_changes": changes})
    result = run_query_template("Q02", {"ring_id": "R3"}, AS_OF, backend=backend)
    row = result.evidence[0].rows[0]
    assert row["status"] == "In Progress"
    assert row["actual_end_local"] is None


def test_q03_drop_rate_and_prb_two_dates() -> None:
    rows = [
        {
            "site_id": "MKC021",
            "ts_local": datetime(2026, 10, 30, 20, 0),
            "sess_drop_rate_pct": 5.0,
            "prb_util_dl_pct": 90.0,
            "file_received_ts_local": datetime(2026, 10, 30, 20, 0),
        },
        {
            "site_id": "MKC021",
            "ts_local": datetime(2026, 10, 17, 20, 0),
            "sess_drop_rate_pct": 0.1,
            "prb_util_dl_pct": 88.0,
            "file_received_ts_local": datetime(2026, 10, 17, 20, 0),
        },
    ]
    backend = DuckDBBackend.from_dataframes({"pm_cell_15min": pd.DataFrame(rows)})
    result = run_query_template(
        "Q03",
        {"sites": ["MKC021"], "d1": datetime(2026, 10, 30), "d2": datetime(2026, 10, 17)},
        datetime(2026, 10, 30, 23, 0),  # after both rows' ts_local, so both are as_of-visible
        backend=backend,
    )
    assert result.evidence[0].row_count == 2


def test_q04_compare_rings() -> None:
    rows = [
        {
            "ring_id": "R3",
            "node_id": "CSR-MKC021",
            "ts_local": datetime(2026, 10, 30, 18, 50),
            "util_out_pct": 95.0,
            "loss_pct": 3.0,
        },
        {
            "ring_id": "R4",
            "node_id": "CSR-MKC041",
            "ts_local": datetime(2026, 10, 30, 18, 50),
            "util_out_pct": 93.0,
            "loss_pct": 0.01,
        },
    ]
    backend = DuckDBBackend.from_dataframes({"fact_transport_5m": pd.DataFrame(rows)})
    result = run_query_template(
        "Q04",
        {"ring_ids": ["R3", "R4"], "t0": datetime(2026, 10, 30, 18, 0), "t1": AS_OF},
        AS_OF,
        backend=backend,
    )
    assert {r["ring_id"] for r in result.evidence[0].rows} == {"R3", "R4"}


def test_q05_worst_drop_rate_right_now() -> None:
    rows = [
        {
            "cell_id": "C1",
            "site_id": "MKC021",
            "ts_local": AS_OF,
            "sess_drop_rate_pct": 9.0,
            "prb_util_dl_pct": 90.0,
            "user_plane_latency_ms": 20.0,
            "file_received_ts_local": AS_OF,
        }
    ]
    backend = DuckDBBackend.from_dataframes({"pm_cell_15min": pd.DataFrame(rows)})
    result = run_query_template("Q05", {}, AS_OF, backend=backend)
    assert result.evidence[0].rows[0]["cell_id"] == "C1"


def test_q06_event_tonight_is_always_visible() -> None:
    events = pd.DataFrame(
        [
            {
                "event_id": "EVT-1",
                "venue_id": "VEN-ARENA",
                "event_type": "Concert",
                "event_name": "Show",
                "start_local": datetime(2026, 10, 30, 20, 0),
                "end_local": datetime(2026, 10, 30, 23, 0),
                "site_id": "MKC021",
                "ring_id": "R3",
            }
        ]
    )
    backend = DuckDBBackend.from_dataframes({"fact_events_context": events})
    result = run_query_template("Q06", {}, datetime(2026, 10, 30, 18, 0), backend=backend)
    assert result.evidence[0].rows[0]["event_id"] == "EVT-1"


def test_q07_weather_alerts_gated_by_as_of() -> None:
    weather = pd.DataFrame(
        [
            {
                "weather_zone": "Z-CENTRAL",
                "ts_local": datetime(2026, 10, 30, 20, 0),
                "active_alert": "ThunderstormWatch",
                "gust_mph": 40.0,
                "precip_in": 0.2,
            }
        ]
    )
    backend = DuckDBBackend.from_dataframes({"ctx_weather_hourly": weather})
    result = run_query_template("Q07", {}, AS_OF, backend=backend)
    assert result.evidence == []
    assert result.warnings


def test_q08_battery_power_alarms_masks_cleared_time() -> None:
    alarms = pd.DataFrame(
        [
            {
                "site_id": "MKC044",
                "specific_problem": "Mains failure",
                "event_type": "environmentalAlarm",
                "event_time_utc": datetime(2026, 10, 30, 22, 0),
                "received_time_utc": datetime(2026, 10, 30, 22, 5),
                "cleared_time_utc": datetime(2026, 10, 31, 1, 0),
            }
        ]
    )
    backend = DuckDBBackend.from_dataframes({"fact_alarms": alarms})
    result = run_query_template("Q08", {}, AS_OF, backend=backend)
    row = result.evidence[0].rows[0]
    assert row["cleared_time_utc"] is None


def test_q09_open_alarms_on_csr() -> None:
    alarms = pd.DataFrame(
        [
            {
                "alarm_id": "A1",
                "ne_id": "CSR-MKC021",
                "specific_problem": "Queue drop threshold",
                "perceived_severity": "Minor",
                "event_time_utc": datetime(2026, 10, 30, 22, 0),
                "received_time_utc": datetime(2026, 10, 30, 22, 5),
                "cleared_time_utc": None,
                "additional_text": None,
            }
        ]
    )
    backend = DuckDBBackend.from_dataframes({"fact_alarms": alarms})
    result = run_query_template("Q09", {"csr": "CSR-MKC021"}, AS_OF, backend=backend)
    assert result.evidence[0].rows[0]["alarm_id"] == "A1"


def test_q10_neighbours_with_backhaul() -> None:
    neighbors = pd.DataFrame([{"source_cell_id": "C-A", "target_cell_id": "C-B"}])
    cells = pd.DataFrame([{"cell_id": "C-B", "site_id": "MKC025"}])
    sites = pd.DataFrame([{"site_id": "MKC025", "ring_id": "R3", "csr_id": "CSR-MKC025"}])
    transport = pd.DataFrame(
        [{"node_id": "CSR-MKC025", "ts_local": datetime(2026, 10, 30, 19, 0), "util_out_pct": 92.0}]
    )
    backend = DuckDBBackend.from_dataframes(
        {
            "inventory_cell_neighbors": neighbors,
            "dim_cell": cells,
            "dim_site": sites,
            "fact_transport_5m": transport,
        }
    )
    result = run_query_template("Q10", {"cell": "C-A"}, AS_OF, backend=backend)
    assert result.evidence[0].rows[0]["target_cell_id"] == "C-B"


def test_q11_care_contacts_last_two_hours() -> None:
    contacts = pd.DataFrame(
        [
            {"serving_site_id": "MKC021", "category": "Slow data", "contact_ts_local": AS_OF},
            {"serving_site_id": "MKC021", "category": "Slow data", "contact_ts_local": AS_OF},
        ]
    )
    backend = DuckDBBackend.from_dataframes({"fact_care_contacts": contacts})
    result = run_query_template("Q11", {}, AS_OF, backend=backend)
    assert result.evidence[0].rows[0]["n"] == 2


def test_q12_similar_tickets_masks_and_trims() -> None:
    notes = "19:44 note one.\nOct 31 00:40 vendor TAC: symptoms match KI-7712."
    tickets = pd.DataFrame(
        [
            {
                "ticket_id": "TT-1",
                "created_ts_local": datetime(2026, 10, 30, 19, 10),
                "closed_ts_local": datetime(2026, 10, 31, 12, 0),
                "title": "t",
                "resolution_code": "Software defect",
                "work_notes": notes,
                "site_id": "MKC021",
            }
        ]
    )
    backend = DuckDBBackend.from_dataframes({"fact_tickets": tickets})
    result = run_query_template("Q12", {"sites": ["MKC021"]}, AS_OF, backend=backend)
    row = result.evidence[0].rows[0]
    assert row["resolution_code"] is None
    assert "KI-7712" not in (row["work_notes"] or "")


def test_q13_ring_members() -> None:
    sites = pd.DataFrame(
        [{"site_id": "MKC021", "site_name": "S1", "csr_id": "CSR-MKC021", "ring_id": "R3"}]
    )
    backend = DuckDBBackend.from_dataframes({"dim_site": sites})
    result = run_query_template("Q13", {"ring_id": "R3"}, AS_OF, backend=backend)
    assert result.evidence[0].rows[0]["site_id"] == "MKC021"


def test_q14_dispatches_today_masks_future_completion() -> None:
    dispatches = pd.DataFrame(
        [
            {
                "dispatch_id": "D1",
                "ticket_id": "TT-1",
                "site_id": "MKC044",
                "work_type": "generator",
                "action_taken": None,
                "parts_replaced": None,
                "outcome": "done",
                "tech_notes": "n",
                "dispatched_ts_local": datetime(2026, 10, 30, 18, 0),
                "arrived_ts_local": datetime(2026, 10, 30, 18, 30),
                "completed_ts_local": datetime(2026, 10, 30, 20, 0),
            }
        ]
    )
    backend = DuckDBBackend.from_dataframes({"fact_dispatches": dispatches})
    result = run_query_template("Q14", {}, AS_OF, backend=backend)
    row = result.evidence[0].rows[0]
    assert row["completed_ts_local"] is None


def test_q15_util_before_change() -> None:
    rows = [
        {
            "node_id": "CSR-MKC021",
            "ts_local": datetime(2026, 10, 17, 19, 0),
            "util_out_pct": 90.0,
            "loss_pct": 0.01,
        },
        {
            "node_id": "CSR-MKC021",
            "ts_local": datetime(2026, 10, 10, 19, 0),
            "util_out_pct": 50.0,
            "loss_pct": 0.01,
        },
    ]
    backend = DuckDBBackend.from_dataframes({"fact_transport_5m": pd.DataFrame(rows)})
    result = run_query_template("Q15", {"csrs": ["CSR-MKC021"]}, AS_OF, backend=backend)
    assert result.evidence[0].row_count == 1
    assert result.evidence[0].rows[0]["max_util"] == pytest.approx(90.0)


def test_q15_threshold_matches_constant() -> None:
    """The literal '70' embedded in Q15's SQL must stay in sync with constants.py."""
    template = _load_templates()["Q15"]
    assert f"> {Q15_HISTORICAL_UTIL_THRESHOLD_PCT:.0f}" in template.sql


def test_q16_threshold_matches_constant() -> None:
    """The literal '0.1' embedded in Q16's SQL must stay in sync with constants.py."""
    template = _load_templates()["Q16"]
    assert f"< {SLEEPING_CELL_VOLUME_RATIO} * b.med" in template.sql


def test_q16_sleeping_cell() -> None:
    from datetime import timedelta

    rows = []
    for day_offset in range(7):
        day = datetime(2026, 10, 23) + timedelta(days=day_offset)
        ts = day.replace(hour=9)
        rows.append(
            {
                "cell_id": "C1",
                "ts_local": ts,
                "dl_volume_gb": 10.0,
                "cell_avail_pct": 100.0,
                "file_received_ts_local": ts,
            }
        )
    sleep_ts = datetime(2026, 10, 30, 9, 0)
    rows.append(
        {
            "cell_id": "C1",
            "ts_local": sleep_ts,
            "dl_volume_gb": 0.1,
            "cell_avail_pct": 100.0,
            "file_received_ts_local": sleep_ts,
        }
    )
    backend = DuckDBBackend.from_dataframes({"pm_cell_15min": pd.DataFrame(rows)})
    result = run_query_template(
        "Q16",
        {"t0": datetime(2026, 10, 30, 8, 0), "t1": datetime(2026, 10, 30, 10, 0)},
        AS_OF,
        backend=backend,
    )
    assert result.evidence[0].rows[0]["cell_id"] == "C1"


def test_q17_ho_success_trend() -> None:
    rows = [
        {"site_id": "MKC021", "ts_local": AS_OF, "ho_sr_pct": 95.0, "file_received_ts_local": AS_OF}
    ]
    backend = DuckDBBackend.from_dataframes({"pm_cell_15min": pd.DataFrame(rows)})
    result = run_query_template("Q17", {"sites": ["MKC021"]}, AS_OF, backend=backend)
    assert result.evidence[0].rows[0]["ho_sr"] == pytest.approx(95.0)


def test_q18_leased_circuit_links() -> None:
    edges = pd.DataFrame(
        [
            {
                "link_id": "LNK-1",
                "a_node": "CSR-MKC021",
                "circuit_id": "C1",
                "circuit_provider": "Acme",
                "shaped_rate_mbps": 1000,
                "medium": "leased_ethernet",
            },
            {
                "link_id": "LNK-2",
                "a_node": "CSR-MKC022",
                "circuit_id": None,
                "circuit_provider": None,
                "shaped_rate_mbps": 1000,
                "medium": "fiber",
            },
        ]
    )
    backend = DuckDBBackend.from_dataframes({"topology_edges": edges})
    result = run_query_template("Q18", {}, AS_OF, backend=backend)
    assert result.evidence[0].row_count == 1


def test_q19_alarm_storm_last_hour() -> None:
    alarms = pd.DataFrame(
        [
            {
                "specific_problem": "Queue drop threshold",
                "perceived_severity": "Minor",
                "event_time_utc": datetime(2026, 10, 30, 23, 0),
                "received_time_utc": datetime(2026, 10, 30, 23, 0),
            }
        ]
    )
    backend = DuckDBBackend.from_dataframes({"fact_alarms": alarms})
    result = run_query_template("Q19", {}, AS_OF, backend=backend)
    assert result.evidence[0].rows[0]["n"] == 1


def test_q20_ul_interference_today() -> None:
    rows = [
        {
            "cell_id": "C1",
            "technology": "NR",
            "ts_local": datetime(2026, 10, 30, 10, 0),
            "ul_noise_rise_db": 9.0,
            "file_received_ts_local": datetime(2026, 10, 30, 10, 0),
        }
    ]
    backend = DuckDBBackend.from_dataframes({"pm_cell_15min": pd.DataFrame(rows)})
    result = run_query_template("Q20", {}, AS_OF, backend=backend)
    assert result.evidence[0].rows[0]["max_ul_noise"] == pytest.approx(9.0)


# --- Generic param-validation behaviour, shared by every template -------------


def test_list_query_templates_covers_all_twenty() -> None:
    templates = list_query_templates()
    assert {t["id"] for t in templates} == {f"Q{i:02d}" for i in range(1, 21)}


def test_unknown_query_id_raises_keyerror() -> None:
    with pytest.raises(KeyError, match="unknown query template"):
        run_query_template("Q99", {}, AS_OF)


def test_unknown_param_is_rejected() -> None:
    import pydantic

    backend = DuckDBBackend.from_dataframes({"dim_site": pd.DataFrame({"site_id": ["MKC021"]})})
    with pytest.raises(pydantic.ValidationError):
        run_query_template("Q13", {"ring_id": "R3", "bogus": "x"}, AS_OF, backend=backend)


def test_missing_required_param_is_rejected() -> None:
    import pydantic

    backend = DuckDBBackend.from_dataframes({"dim_site": pd.DataFrame({"site_id": ["MKC021"]})})
    with pytest.raises(pydantic.ValidationError):
        run_query_template("Q13", {}, AS_OF, backend=backend)


def test_bad_pattern_param_is_rejected() -> None:
    backend = DuckDBBackend.from_dataframes({"dim_site": pd.DataFrame({"site_id": ["MKC021"]})})
    with pytest.raises(ValueError, match="does not match pattern"):
        run_query_template("Q13", {"ring_id": "R9"}, AS_OF, backend=backend)


def test_wrong_type_param_is_rejected() -> None:
    import pydantic

    nodes = pd.DataFrame(
        {"node_id": ["CSR-MKC021"], "node_type": ["CSR"], "site_id": ["MKC021"], "ring_id": ["R3"]}
    )
    hist = pd.DataFrame(
        {
            "node_id": ["CSR-MKC021"],
            "sw_build": ["7.5.0"],
            "change_id": [None],
            "effective_from_local": [datetime(2026, 1, 1)],
            "effective_to_local": [None],
        }
    )
    backend = DuckDBBackend.from_dataframes(
        {"inventory_sw_history": hist, "inventory_transport_nodes": nodes}
    )
    with pytest.raises(pydantic.ValidationError):
        run_query_template("Q01", {"build": {"not": "a string"}}, AS_OF, backend=backend)
