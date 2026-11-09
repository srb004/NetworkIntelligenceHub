"""Tests for nih.tools.detect (fixture-driven, DuckDB in-memory).

Where this sits in the flow:
    Unit tests for each signal's threshold logic on tiny fixtures, including
    the sleeping-cell ratio and the "high PRB/queue-drops alone is
    informational, not an incident" rule.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd

from nih.data.duckdb_backend import DuckDBBackend
from nih.tools.detect import Anomaly, detect_anomalies, group_incidents

AS_OF = datetime(2026, 10, 30, 19, 15)

_EMPTY_PM_CELL_15MIN = pd.DataFrame(
    columns=[
        "ts_local",
        "cell_id",
        "site_id",
        "technology",
        "rrc_conn_att",
        "rrc_conn_succ",
        "sess_rel_total",
        "sess_rel_abnormal",
        "prb_util_dl_pct",
        "dl_volume_gb",
        "avg_active_users",
        "dl_user_thp_mbps",
        "ho_att",
        "ho_succ",
        "ul_noise_rise_db",
        "cell_avail_pct",
        "file_received_ts_local",
    ]
)
_EMPTY_FACT_TRANSPORT_5M = pd.DataFrame(
    columns=[
        "node_id",
        "ring_id",
        "ts_local",
        "util_out_pct",
        "loss_pct",
        "out_queue_drops",
        "in_crc_errors",
        "oper_status",
    ]
)


def _pm_row(ts: datetime, cell_id: str, site_id: str, **overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "ts_local": ts,
        "cell_id": cell_id,
        "site_id": site_id,
        "technology": "NR",
        "rrc_conn_att": 100,
        "rrc_conn_succ": 100,
        "sess_rel_total": 200,
        "sess_rel_abnormal": 1,
        "prb_util_dl_pct": 50.0,
        "dl_volume_gb": 10.0,
        "avg_active_users": 50,
        "dl_user_thp_mbps": 50.0,
        "ho_att": 30,
        "ho_succ": 30,
        "ul_noise_rise_db": 1.0,
        "cell_avail_pct": 100.0,
        "file_received_ts_local": ts,
    }
    base.update(overrides)
    return base


def test_detect_anomalies_flags_drop_rate_above_healthy_threshold() -> None:
    """A 5% drop rate (threshold 1%) is flagged as a site anomaly."""
    rows = [
        _pm_row(AS_OF, "C1", "MKC021", sess_rel_total=200, sess_rel_abnormal=10),
    ]
    backend = DuckDBBackend.from_dataframes(
        {"pm_cell_15min": pd.DataFrame(rows), "fact_transport_5m": _EMPTY_FACT_TRANSPORT_5M}
    )

    anomalies = detect_anomalies(AS_OF, backend=backend)

    drop_anomalies = [a for a in anomalies if a.signal == "sess_drop_rate_pct"]
    assert len(drop_anomalies) == 1
    assert drop_anomalies[0].entity_id == "MKC021"
    assert drop_anomalies[0].observed_value == 5.0


def test_detect_anomalies_sleeping_cell() -> None:
    """A cell at 3% of its 7-day same-hour baseline, 100% available, is a sleeping cell."""
    rows = []
    for day_offset in range(1, 8):
        ts = AS_OF - timedelta(days=day_offset)
        rows.append(_pm_row(ts, "C1", "MKC038", dl_volume_gb=10.0))
    rows.append(_pm_row(AS_OF, "C1", "MKC038", dl_volume_gb=0.3))
    backend = DuckDBBackend.from_dataframes(
        {"pm_cell_15min": pd.DataFrame(rows), "fact_transport_5m": _EMPTY_FACT_TRANSPORT_5M}
    )

    anomalies = detect_anomalies(AS_OF, backend=backend)

    sleeping = [a for a in anomalies if a.signal == "sleeping_cell_volume_ratio"]
    assert len(sleeping) == 1
    assert sleeping[0].entity_id == "C1"
    assert sleeping[0].baseline_value == 10.0


def _alarm_row(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "alarm_id": "A1",
        "event_time_utc": AS_OF + timedelta(hours=4),
        "event_time_local": AS_OF,
        "cleared_time_utc": None,
        "cleared_time_local": None,
        "received_time_utc": AS_OF + timedelta(hours=4),
        "ne_type": "RAN_NODE",
        "ne_id": "NODE-1",
        "site_id": "MKC045",
        "ring_id": "R3",
        "managed_object": "NODE-1",
        "event_type": "equipmentAlarm",
        "probable_cause": "transmitterFailure",
        "specific_problem": "VSWR over threshold",
        "perceived_severity": "Minor",
        "additional_text": None,
        "maintenance_flag": False,
        "ack_state": "unacknowledged",
        "correlated_ticket_id": None,
    }
    base.update(overrides)
    return base


def test_detect_anomalies_thp_degradation_at_comparable_load() -> None:
    """A ~50% throughput drop at comparable load is flagged, not explained by higher PRB."""
    rows = []
    for day_offset in range(1, 8):
        ts = AS_OF - timedelta(days=day_offset)
        rows.append(_pm_row(ts, "C1", "MKC013", dl_user_thp_mbps=100.0, prb_util_dl_pct=50.0))
    rows.append(_pm_row(AS_OF, "C1", "MKC013", dl_user_thp_mbps=50.0, prb_util_dl_pct=52.0))
    backend = DuckDBBackend.from_dataframes(
        {"pm_cell_15min": pd.DataFrame(rows), "fact_transport_5m": _EMPTY_FACT_TRANSPORT_5M}
    )

    anomalies = detect_anomalies(AS_OF, backend=backend)

    thp = [a for a in anomalies if a.signal == "thp_degradation_pct"]
    assert len(thp) == 1
    assert thp[0].entity_id == "MKC013"
    assert thp[0].baseline_value == 100.0


def test_detect_anomalies_thp_drop_explained_by_higher_load_not_flagged() -> None:
    """A throughput drop fully explained by much higher PRB utilisation isn't a fault."""
    rows = []
    for day_offset in range(1, 8):
        ts = AS_OF - timedelta(days=day_offset)
        rows.append(_pm_row(ts, "C1", "MKC013", dl_user_thp_mbps=100.0, prb_util_dl_pct=50.0))
    rows.append(_pm_row(AS_OF, "C1", "MKC013", dl_user_thp_mbps=50.0, prb_util_dl_pct=95.0))
    backend = DuckDBBackend.from_dataframes(
        {"pm_cell_15min": pd.DataFrame(rows), "fact_transport_5m": _EMPTY_FACT_TRANSPORT_5M}
    )

    anomalies = detect_anomalies(AS_OF, backend=backend)

    assert [a for a in anomalies if a.signal == "thp_degradation_pct"] == []


def test_detect_anomalies_traffic_drop_with_alarm() -> None:
    """A ~60% volume drop co-occurring with a VSWR alarm on the same site is flagged."""
    rows = []
    for day_offset in range(1, 8):
        ts = AS_OF - timedelta(days=day_offset)
        rows.append(_pm_row(ts, "C1", "MKC045", dl_volume_gb=10.0))
    rows.append(_pm_row(AS_OF, "C1", "MKC045", dl_volume_gb=4.0))
    backend = DuckDBBackend.from_dataframes(
        {
            "pm_cell_15min": pd.DataFrame(rows),
            "fact_transport_5m": _EMPTY_FACT_TRANSPORT_5M,
            "fact_alarms": pd.DataFrame([_alarm_row(site_id="MKC045")]),
        }
    )

    anomalies = detect_anomalies(AS_OF, backend=backend)

    drop_with_alarm = [a for a in anomalies if a.signal == "traffic_drop_with_alarm"]
    assert len(drop_with_alarm) == 1
    assert drop_with_alarm[0].entity_id == "C1"


def test_detect_anomalies_traffic_drop_without_alarm_not_flagged() -> None:
    """The same volume drop with no equipment alarm on the site isn't flagged."""
    rows = []
    for day_offset in range(1, 8):
        ts = AS_OF - timedelta(days=day_offset)
        rows.append(_pm_row(ts, "C1", "MKC045", dl_volume_gb=10.0))
    rows.append(_pm_row(AS_OF, "C1", "MKC045", dl_volume_gb=4.0))
    backend = DuckDBBackend.from_dataframes(
        {"pm_cell_15min": pd.DataFrame(rows), "fact_transport_5m": _EMPTY_FACT_TRANSPORT_5M}
    )

    anomalies = detect_anomalies(AS_OF, backend=backend)

    assert [a for a in anomalies if a.signal == "traffic_drop_with_alarm"] == []


def test_detect_anomalies_link_down_is_critical() -> None:
    """oper_status != 'up' is always a critical anomaly, no baseline needed."""
    rows = [
        {
            "node_id": "CSR-MKC048",
            "ring_id": "R5",
            "ts_local": AS_OF,
            "util_out_pct": 0.0,
            "loss_pct": 0.0,
            "out_queue_drops": 0,
            "in_crc_errors": 0,
            "oper_status": "down",
        }
    ]
    backend = DuckDBBackend.from_dataframes(
        {"pm_cell_15min": _EMPTY_PM_CELL_15MIN, "fact_transport_5m": pd.DataFrame(rows)}
    )

    anomalies = detect_anomalies(AS_OF, backend=backend)

    link_down = [a for a in anomalies if a.signal == "link_down"]
    assert len(link_down) == 1
    assert link_down[0].severity == "critical"


def test_detect_anomalies_queue_drops_compared_to_baseline_not_bare_nonzero() -> None:
    """Queue drops only slightly above a high baseline are not flagged (INC-1009 look-alike)."""
    rows = []
    for day_offset in range(1, 8):
        ts = AS_OF - timedelta(days=day_offset)
        rows.append(
            {
                "node_id": "CSR-MKC021",
                "ring_id": "R3",
                "ts_local": ts,
                "util_out_pct": 80.0,
                "loss_pct": 0.01,
                "out_queue_drops": 10000,
                "in_crc_errors": 0,
                "oper_status": "up",
            }
        )
    rows.append(
        {
            "node_id": "CSR-MKC021",
            "ring_id": "R3",
            "ts_local": AS_OF,
            "util_out_pct": 90.0,
            "loss_pct": 0.01,
            "out_queue_drops": 12000,  # only 1.2x baseline -- not 3x
            "in_crc_errors": 0,
            "oper_status": "up",
        }
    )
    backend = DuckDBBackend.from_dataframes(
        {"pm_cell_15min": _EMPTY_PM_CELL_15MIN, "fact_transport_5m": pd.DataFrame(rows)}
    )

    anomalies = detect_anomalies(AS_OF, backend=backend)

    assert [a for a in anomalies if a.signal == "out_queue_drops"] == []


def test_detect_anomalies_queue_drops_flagged_as_info_when_far_above_baseline() -> None:
    """Queue drops well above baseline (>3x) are flagged, but at info severity."""
    rows = []
    for day_offset in range(1, 8):
        ts = AS_OF - timedelta(days=day_offset)
        rows.append(
            {
                "node_id": "CSR-MKC021",
                "ring_id": "R3",
                "ts_local": ts,
                "util_out_pct": 80.0,
                "loss_pct": 0.01,
                "out_queue_drops": 1000,
                "in_crc_errors": 0,
                "oper_status": "up",
            }
        )
    rows.append(
        {
            "node_id": "CSR-MKC021",
            "ring_id": "R3",
            "ts_local": AS_OF,
            "util_out_pct": 95.0,
            "loss_pct": 0.01,
            "out_queue_drops": 50000,  # 50x baseline
            "in_crc_errors": 0,
            "oper_status": "up",
        }
    )
    backend = DuckDBBackend.from_dataframes(
        {"pm_cell_15min": _EMPTY_PM_CELL_15MIN, "fact_transport_5m": pd.DataFrame(rows)}
    )

    anomalies = detect_anomalies(AS_OF, backend=backend)

    queue_anomalies = [a for a in anomalies if a.signal == "out_queue_drops"]
    assert len(queue_anomalies) == 1
    assert queue_anomalies[0].severity == "info"


def test_group_incidents_high_prb_alone_is_informational_not_incident() -> None:
    """A site anomaly list with only `high_prb` (info) goes to informational, not incidents."""
    anomalies = [
        Anomaly(
            entity_type="site",
            entity_id="MKC021",
            signal="high_prb",
            observed_value=92.0,
            threshold=85.0,
            severity="info",
            evidence_id="e1",
        )
    ]
    dim_site = pd.DataFrame([{"site_id": "MKC021", "ring_id": "R3"}])
    backend = DuckDBBackend.from_dataframes({"dim_site": dim_site})

    incidents, informational = group_incidents(anomalies, AS_OF, backend=backend)

    assert incidents == []
    assert len(informational) == 1
    assert informational[0]["ring_id"] == "R3"


def test_group_incidents_clusters_real_anomalies_into_an_incident() -> None:
    """A site with a real (non-info) anomaly becomes a candidate incident."""
    anomalies = [
        Anomaly(
            entity_type="site",
            entity_id="MKC021",
            signal="sess_drop_rate_pct",
            observed_value=5.0,
            threshold=1.0,
            severity="critical",
            evidence_id="e1",
        ),
        Anomaly(
            entity_type="site",
            entity_id="MKC021",
            signal="high_prb",
            observed_value=92.0,
            threshold=85.0,
            severity="info",
            evidence_id="e2",
        ),
    ]
    dim_site = pd.DataFrame([{"site_id": "MKC021", "ring_id": "R3"}])
    backend = DuckDBBackend.from_dataframes({"dim_site": dim_site})

    incidents, informational = group_incidents(anomalies, AS_OF, backend=backend)

    assert informational == []
    assert len(incidents) == 1
    assert incidents[0].ring_id == "R3"
    assert incidents[0].severity == "critical"
    assert incidents[0].site_ids == ["MKC021"]
    assert "sess_drop_rate_pct" in incidents[0].top_symptoms
    assert "high_prb" not in incidents[0].top_symptoms


def test_group_incidents_resolves_cell_anomaly_to_its_site_and_ring() -> None:
    """A cell-grain anomaly's site/ring is resolved via dim_cell + dim_site."""
    anomalies = [
        Anomaly(
            entity_type="cell",
            entity_id="MKC038-CL",
            signal="sleeping_cell_volume_ratio",
            observed_value=0.3,
            baseline_value=10.0,
            threshold=1.0,
            severity="warning",
            evidence_id="e1",
        )
    ]
    dim_cell = pd.DataFrame([{"cell_id": "MKC038-CL", "site_id": "MKC038"}])
    dim_site = pd.DataFrame([{"site_id": "MKC038", "ring_id": "R4"}])
    backend = DuckDBBackend.from_dataframes({"dim_cell": dim_cell, "dim_site": dim_site})

    incidents, informational = group_incidents(anomalies, AS_OF, backend=backend)

    assert informational == []
    assert len(incidents) == 1
    assert incidents[0].ring_id == "R4"
    assert incidents[0].site_ids == ["MKC038"]


def _rrc_anomaly(site_id: str) -> Anomaly:
    return Anomaly(
        entity_type="site",
        entity_id=site_id,
        signal="rrc_setup_sr_pct",
        observed_value=92.0,
        threshold=99.0,
        severity="warning",
        evidence_id=f"e-{site_id}",
    )


def test_group_incidents_market_wide_merges_rings_and_attaches_core_alarm() -> None:
    """Anomalies spanning >= MARKET_WIDE_RING_THRESHOLD rings merge into one market incident."""
    anomalies = [_rrc_anomaly("MKC001"), _rrc_anomaly("MKC011"), _rrc_anomaly("MKC021")]
    dim_site = pd.DataFrame(
        [
            {"site_id": "MKC001", "ring_id": "R1"},
            {"site_id": "MKC011", "ring_id": "R2"},
            {"site_id": "MKC021", "ring_id": "R3"},
        ]
    )
    fact_alarms = pd.DataFrame(
        [
            _alarm_row(
                alarm_id="CORE-1",
                ne_type="CORE",
                ne_id="AMF-POOL1-02",
                site_id=None,
                ring_id=None,
                probable_cause="resourceAtOrNearingCapacity",
                specific_problem="Processing overload",
            )
        ]
    )
    backend = DuckDBBackend.from_dataframes({"dim_site": dim_site, "fact_alarms": fact_alarms})

    incidents, informational = group_incidents(anomalies, AS_OF, backend=backend)

    assert informational == []
    assert len(incidents) == 1
    incident = incidents[0]
    assert incident.scope == "market"
    assert incident.ring_id is None
    assert incident.rings == ["R1", "R2", "R3"]
    assert incident.site_ids == ["MKC001", "MKC011", "MKC021"]
    assert len(incident.core_evidence) == 1


def test_detect_anomalies_nan_site_id_does_not_crash_and_yields_no_entity_id() -> None:
    """A NULL-joined/all-NULL site_id column round-trips as NaN, not a crash (entity_id=None)."""
    rows = [
        _pm_row(AS_OF, "C1", float("nan"), sess_rel_total=200, sess_rel_abnormal=10),
    ]
    backend = DuckDBBackend.from_dataframes(
        {"pm_cell_15min": pd.DataFrame(rows), "fact_transport_5m": _EMPTY_FACT_TRANSPORT_5M}
    )

    anomalies = detect_anomalies(AS_OF, backend=backend)

    drop_anomalies = [a for a in anomalies if a.signal == "sess_drop_rate_pct"]
    assert len(drop_anomalies) == 1
    assert drop_anomalies[0].entity_id is None


def test_group_incidents_tolerates_anomaly_with_no_entity_id() -> None:
    """A None entity_id (NULL-joined row) doesn't break the sorted()-over-ids grouping step."""
    anomalies = [
        _rrc_anomaly("MKC021"),
        Anomaly(
            entity_type="site",
            entity_id=None,
            signal="sess_drop_rate_pct",
            observed_value=5.0,
            threshold=1.0,
            severity="warning",
            evidence_id="e-unscoped",
        ),
    ]
    dim_site = pd.DataFrame([{"site_id": "MKC021", "ring_id": "R3"}])
    backend = DuckDBBackend.from_dataframes({"dim_site": dim_site})

    incidents, informational = group_incidents(anomalies, AS_OF, backend=backend)

    assert informational == []
    assert {i.ring_id for i in incidents} == {"R3", None}


def test_group_incidents_two_rings_stays_per_ring_no_market_merge() -> None:
    """Below MARKET_WIDE_RING_THRESHOLD, incidents stay separate per ring."""
    anomalies = [_rrc_anomaly("MKC001"), _rrc_anomaly("MKC011")]
    dim_site = pd.DataFrame(
        [
            {"site_id": "MKC001", "ring_id": "R1"},
            {"site_id": "MKC011", "ring_id": "R2"},
        ]
    )
    backend = DuckDBBackend.from_dataframes({"dim_site": dim_site})

    incidents, informational = group_incidents(anomalies, AS_OF, backend=backend)

    assert informational == []
    assert len(incidents) == 2
    assert {i.ring_id for i in incidents} == {"R1", "R2"}
    assert all(i.scope == "ring" for i in incidents)
