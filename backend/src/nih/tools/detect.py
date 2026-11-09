"""Anomaly / candidate-incident detection.

Where this sits in the flow:
    nih_silver.pm_cell_15min / nih_gold.fact_transport_5m -> [this module] ->
    triage / supervisor (LangGraph node, M5) -- turns raw KPI drift into
    candidate incidents an agent can investigate.

What it does:
    `detect_anomalies` compares every site/cell/CSR's current KPIs (over the
    last `lookback_minutes`) against (a) absolute health thresholds and (b)
    a same-hour-of-day baseline **median** across the 7 days before as_of
    (as_of-safe throughout). `group_incidents` clusters the anomalies by
    ring into candidate incidents, separating out a "high PRB alone, KPIs
    otherwise healthy" site as merely informational -- not an incident (the
    INC-1009 look-alike: the hub must not over-react to expected load) --
    and, when anomalies span most of the market at once (a core-domain
    fault, not a ring-local one), merging them into a single `scope="market"`
    incident instead of one per ring.

Key domain notes:
    - Both functions deliberately do **not** return `ToolResult` (unlike
      every M3-A tool) -- they are batch/analytical functions over a typed
      list, not a single cited evidence lookup; `nih.tools.registry` widens
      `ToolSpec.handler`'s type to accommodate this, documented there.
    - `_detect_*` helpers run ONE set-based query across *every* site/cell/
      CSR at once (never a per-entity loop), consistent with every M3-A
      tool's style.
    - Two signals are deliberately **generic**, not tied to one incident's
      exact symptom, so they catch a whole failure-mode family rather than
      one fixture: `thp_degradation_pct` (any site-wide throughput collapse
      at comparable-or-lower load, e.g. thermal throttling) and
      `traffic_drop_with_alarm` (any cell-grain traffic collapse that
      co-occurs with a physical equipment/environment alarm on the same
      site, e.g. antenna misalignment, HVAC, VSWR).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Literal

from pydantic import BaseModel, Field

from nih.config.constants import (
    CELL_AVAIL_HEALTHY_PCT,
    DEFAULT_DETECTION_LOOKBACK_MINUTES,
    DEGRADED_LOSS_FLOOR_PCT,
    DETECTION_BASELINE_LOOKBACK_DAYS,
    HIGH_PRB_INFORMATIONAL_THRESHOLD_PCT,
    HO_SR_HEALTHY_PCT,
    MARKET_WIDE_RING_THRESHOLD,
    RRC_SR_HEALTHY_PCT,
    SESS_DROP_RATE_HEALTHY_PCT,
    SLEEPING_CELL_VOLUME_RATIO,
    THP_DROP_RATIO,
    THP_LOAD_COMPARABLE_TOLERANCE_PCT,
    TRAFFIC_DROP_ALARM_CAUSES,
    TRANSPORT_COUNTER_ANOMALY_MULTIPLIER,
    UL_NOISE_RISE_HEALTHY_DB,
    VOLUME_DROP_RATIO,
)
from nih.data import dialect
from nih.data.base import DataBackend
from nih.data.errors import DataUnavailableError
from nih.data.factory import get_backend
from nih.tools import asof
from nih.tools.alarms import get_core_alarms
from nih.tools.evidence import Evidence, opt_float, opt_str

logger = logging.getLogger(__name__)

Severity = Literal["info", "warning", "critical"]


class Anomaly(BaseModel):
    """One entity/signal reading outside its healthy range at `as_of`.

    `entity_id` is `None` when the source row's id column came back NULL --
    e.g. a market-wide/core signal with no single owning entity, or a row
    from a NULL join -- a legitimate missing value, not a data error.
    """

    entity_type: Literal["site", "cell", "csr"]
    entity_id: str | None
    ring_id: str | None = None
    signal: str
    observed_value: float
    baseline_value: float | None = None
    threshold: float
    severity: Severity
    evidence_id: str


class CandidateIncident(BaseModel):
    """A cluster of anomalies grouped into one candidate incident.

    `scope="market"` incidents (anomalies spanning
    `MARKET_WIDE_RING_THRESHOLD`+ rings at once -- a core-domain fault, not
    a ring-local one) have `ring_id=None` and `rings` populated instead, and
    carry any active CORE alarm as `core_evidence`.
    """

    incident_id: str
    start_local: datetime
    ring_id: str | None
    site_ids: list[str]
    top_symptoms: list[str]
    severity: Literal["warning", "critical"]
    anomalies: list[Anomaly] = Field(default_factory=list)
    scope: Literal["ring", "market"] = "ring"
    rings: list[str] = Field(default_factory=list)
    core_evidence: list[Evidence] = Field(default_factory=list)


def _baseline_value(baseline_row: object, col: str) -> float | None:
    """Pull one baseline column out of a (possibly absent) baseline row, NaN-safe."""
    if baseline_row is None:
        return None
    return opt_float(baseline_row[col])  # type: ignore[index]


def _band_minutes(as_of: datetime, lookback_minutes: int) -> tuple[int, int]:
    """Minutes-since-midnight for `[as_of - lookback_minutes, as_of]`'s time-of-day.

    Used to match the *same time-of-day band* on each of the 7 baseline
    days -- a plain ANSI `EXTRACT(HOUR/MINUTE FROM ...)` comparison, no
    Spark-only `hour()`. Does not handle a window crossing midnight (a
    documented scope limitation -- no replay scenario needs it).
    """
    start = as_of - timedelta(minutes=lookback_minutes)
    return start.hour * 60 + start.minute, as_of.hour * 60 + as_of.minute


def _site_kpi_anomalies(
    as_of: datetime, lookback_minutes: int, backend: DataBackend
) -> list[Anomaly]:
    """Site-grain anomalies: drop rate, HO success, RRC success, availability, high-PRB info."""
    window_start = as_of - timedelta(minutes=lookback_minutes)
    baseline_start = as_of - timedelta(days=DETECTION_BASELINE_LOOKBACK_DAYS)
    baseline_end = as_of - timedelta(days=1)
    band_start_min, band_end_min = _band_minutes(as_of, lookback_minutes)
    as_of_filter = asof.cell_pm_filter(as_of)

    current_sql = f"""
        SELECT site_id,
            SUM(rrc_conn_succ) AS rrc_conn_succ, SUM(rrc_conn_att) AS rrc_conn_att,
            SUM(sess_rel_abnormal) AS sess_rel_abnormal, SUM(sess_rel_total) AS sess_rel_total,
            SUM(ho_succ) AS ho_succ, SUM(ho_att) AS ho_att,
            MIN(cell_avail_pct) AS min_cell_avail_pct,
            AVG(prb_util_dl_pct) AS avg_prb_util_dl_pct,
            AVG(dl_user_thp_mbps) AS avg_dl_user_thp_mbps
        FROM {backend.table("pm_cell_15min")}
        WHERE ts_local BETWEEN :window_start AND :as_of
          AND {as_of_filter.where_sql}
        GROUP BY site_id
    """
    current = backend.query(current_sql, {"window_start": window_start, **as_of_filter.params})
    if current.empty:
        return []

    baseline_sql = f"""
        WITH daily AS (
            SELECT site_id, CAST(ts_local AS DATE) AS d,
                SUM(rrc_conn_succ) AS rrc_conn_succ, SUM(rrc_conn_att) AS rrc_conn_att,
                SUM(sess_rel_abnormal) AS sess_rel_abnormal, SUM(sess_rel_total) AS sess_rel_total,
                SUM(ho_succ) AS ho_succ, SUM(ho_att) AS ho_att,
                AVG(dl_user_thp_mbps) AS avg_dl_user_thp_mbps,
                AVG(prb_util_dl_pct) AS avg_prb_util_dl_pct
            FROM {backend.table("pm_cell_15min")}
            WHERE ts_local BETWEEN :baseline_start AND :baseline_end
              AND (EXTRACT(HOUR FROM ts_local) * 60 + EXTRACT(MINUTE FROM ts_local))
                  BETWEEN :band_start_min AND :band_end_min
              AND {as_of_filter.where_sql}
            GROUP BY site_id, CAST(ts_local AS DATE)
        )
        SELECT site_id,
            PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY
                CASE WHEN sess_rel_total > 0 THEN sess_rel_abnormal * 100.0 / sess_rel_total END
            ) AS drop_rate_median,
            PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY
                CASE WHEN ho_att > 0 THEN ho_succ * 100.0 / ho_att END
            ) AS ho_sr_median,
            PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY
                CASE WHEN rrc_conn_att > 0 THEN rrc_conn_succ * 100.0 / rrc_conn_att END
            ) AS rrc_sr_median,
            PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY avg_dl_user_thp_mbps) AS thp_median,
            PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY avg_prb_util_dl_pct) AS prb_median
        FROM daily
        GROUP BY site_id
    """
    baseline = backend.query(
        baseline_sql,
        {
            "baseline_start": baseline_start,
            "baseline_end": baseline_end,
            "band_start_min": band_start_min,
            "band_end_min": band_end_min,
            **as_of_filter.params,
        },
    )
    baseline_by_site = baseline.set_index("site_id") if not baseline.empty else baseline

    anomalies: list[Anomaly] = []
    for _, row in current.iterrows():
        site_id = opt_str(row["site_id"])
        sess_rel_total = opt_float(row["sess_rel_total"])
        sess_rel_abnormal = opt_float(row["sess_rel_abnormal"]) or 0.0
        ho_att = opt_float(row["ho_att"])
        ho_succ = opt_float(row["ho_succ"]) or 0.0
        rrc_conn_att = opt_float(row["rrc_conn_att"])
        rrc_conn_succ = opt_float(row["rrc_conn_succ"]) or 0.0
        drop_rate = sess_rel_abnormal * 100.0 / sess_rel_total if sess_rel_total else None
        ho_sr = ho_succ * 100.0 / ho_att if ho_att else None
        rrc_sr = rrc_conn_succ * 100.0 / rrc_conn_att if rrc_conn_att else None
        min_cell_avail_pct = opt_float(row["min_cell_avail_pct"])
        avg_prb_util_dl_pct = opt_float(row["avg_prb_util_dl_pct"])
        avg_dl_user_thp_mbps = opt_float(row["avg_dl_user_thp_mbps"])
        baseline_row = (
            baseline_by_site.loc[site_id]
            if not baseline.empty and site_id in baseline_by_site.index
            else None
        )

        evidence_id = f"detect_anomalies:site:{site_id}:{as_of.isoformat()}"
        if drop_rate is not None and drop_rate > SESS_DROP_RATE_HEALTHY_PCT:
            anomalies.append(
                Anomaly(
                    entity_type="site",
                    entity_id=site_id,
                    signal="sess_drop_rate_pct",
                    observed_value=drop_rate,
                    baseline_value=_baseline_value(baseline_row, "drop_rate_median"),
                    threshold=SESS_DROP_RATE_HEALTHY_PCT,
                    severity="critical"
                    if drop_rate > SESS_DROP_RATE_HEALTHY_PCT * 2
                    else "warning",
                    evidence_id=evidence_id,
                )
            )
        if ho_sr is not None and ho_sr < HO_SR_HEALTHY_PCT:
            anomalies.append(
                Anomaly(
                    entity_type="site",
                    entity_id=site_id,
                    signal="ho_sr_pct",
                    observed_value=ho_sr,
                    baseline_value=_baseline_value(baseline_row, "ho_sr_median"),
                    threshold=HO_SR_HEALTHY_PCT,
                    severity="critical" if ho_sr < HO_SR_HEALTHY_PCT - 10 else "warning",
                    evidence_id=evidence_id,
                )
            )
        if rrc_sr is not None and rrc_sr < RRC_SR_HEALTHY_PCT:
            anomalies.append(
                Anomaly(
                    entity_type="site",
                    entity_id=site_id,
                    signal="rrc_setup_sr_pct",
                    observed_value=rrc_sr,
                    baseline_value=_baseline_value(baseline_row, "rrc_sr_median"),
                    threshold=RRC_SR_HEALTHY_PCT,
                    severity="critical" if rrc_sr < RRC_SR_HEALTHY_PCT - 10 else "warning",
                    evidence_id=evidence_id,
                )
            )
        if min_cell_avail_pct is not None and min_cell_avail_pct < CELL_AVAIL_HEALTHY_PCT:
            anomalies.append(
                Anomaly(
                    entity_type="site",
                    entity_id=site_id,
                    signal="cell_avail_pct",
                    observed_value=min_cell_avail_pct,
                    threshold=CELL_AVAIL_HEALTHY_PCT,
                    severity="critical" if min_cell_avail_pct < 50.0 else "warning",
                    evidence_id=evidence_id,
                )
            )
        if (
            avg_prb_util_dl_pct is not None
            and avg_prb_util_dl_pct > HIGH_PRB_INFORMATIONAL_THRESHOLD_PCT
        ):
            anomalies.append(
                Anomaly(
                    entity_type="site",
                    entity_id=site_id,
                    signal="high_prb",
                    observed_value=avg_prb_util_dl_pct,
                    threshold=HIGH_PRB_INFORMATIONAL_THRESHOLD_PCT,
                    severity="info",
                    evidence_id=evidence_id,
                )
            )
        baseline_thp = _baseline_value(baseline_row, "thp_median")
        baseline_prb = _baseline_value(baseline_row, "prb_median")
        comparable_or_lower_load = (
            baseline_prb is None
            or avg_prb_util_dl_pct is None
            or avg_prb_util_dl_pct <= baseline_prb + THP_LOAD_COMPARABLE_TOLERANCE_PCT
        )
        if (
            baseline_thp is not None
            and baseline_thp > 0
            and avg_dl_user_thp_mbps is not None
            and avg_dl_user_thp_mbps <= (1 - THP_DROP_RATIO) * baseline_thp
            and comparable_or_lower_load
        ):
            anomalies.append(
                Anomaly(
                    entity_type="site",
                    entity_id=site_id,
                    signal="thp_degradation_pct",
                    observed_value=avg_dl_user_thp_mbps,
                    baseline_value=baseline_thp,
                    threshold=(1 - THP_DROP_RATIO) * baseline_thp,
                    severity="warning",
                    evidence_id=evidence_id,
                )
            )
    return anomalies


def _sites_with_equipment_alarm(as_of: datetime, backend: DataBackend) -> set[str]:
    """Sites with an active physical equipment/environment alarm at `as_of`.

    Used by the generic `traffic_drop_with_alarm` signal: a volume collapse
    co-occurring with e.g. a VSWR/HVAC/temperature alarm on the same site
    points at a physical fault, not a software/capacity one.
    """
    try:
        as_of_utc = asof.as_of_to_utc(as_of)
        visibility = asof.alarms_filter(as_of_utc)
        cause_clause, cause_params = dialect.in_clause(
            "probable_cause", sorted(TRAFFIC_DROP_ALARM_CAUSES), "cause"
        )
        sql = f"""
            SELECT DISTINCT site_id
            FROM {backend.table("fact_alarms")}
            WHERE site_id IS NOT NULL
              AND {cause_clause}
              AND {visibility.where_sql}
              AND (cleared_time_utc IS NULL OR cleared_time_utc > :as_of_utc)
        """
        df = backend.query(sql, {**cause_params, **visibility.params})
    except DataUnavailableError:
        return set()
    return set() if df.empty else set(df["site_id"])


def _cell_anomalies(as_of: datetime, lookback_minutes: int, backend: DataBackend) -> list[Anomaly]:
    """Cell-grain anomalies: sleeping cell, UL interference, traffic-drop-with-alarm."""
    window_start = as_of - timedelta(minutes=lookback_minutes)
    baseline_start = as_of - timedelta(days=DETECTION_BASELINE_LOOKBACK_DAYS)
    baseline_end = as_of - timedelta(days=1)
    band_start_min, band_end_min = _band_minutes(as_of, lookback_minutes)
    as_of_filter = asof.cell_pm_filter(as_of)

    current_sql = f"""
        SELECT cell_id, site_id,
            AVG(dl_volume_gb) AS avg_dl_volume_gb, MIN(cell_avail_pct) AS min_cell_avail_pct,
            MAX(ul_noise_rise_db) AS max_ul_noise_rise_db
        FROM {backend.table("pm_cell_15min")}
        WHERE ts_local BETWEEN :window_start AND :as_of
          AND {as_of_filter.where_sql}
        GROUP BY cell_id, site_id
    """
    current = backend.query(current_sql, {"window_start": window_start, **as_of_filter.params})
    if current.empty:
        return []

    baseline_sql = f"""
        WITH daily AS (
            SELECT cell_id, CAST(ts_local AS DATE) AS d, AVG(dl_volume_gb) AS avg_dl_volume_gb
            FROM {backend.table("pm_cell_15min")}
            WHERE ts_local BETWEEN :baseline_start AND :baseline_end
              AND (EXTRACT(HOUR FROM ts_local) * 60 + EXTRACT(MINUTE FROM ts_local))
                  BETWEEN :band_start_min AND :band_end_min
              AND {as_of_filter.where_sql}
            GROUP BY cell_id, CAST(ts_local AS DATE)
        )
        SELECT cell_id,
            PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY avg_dl_volume_gb) AS volume_median
        FROM daily
        GROUP BY cell_id
    """
    baseline = backend.query(
        baseline_sql,
        {
            "baseline_start": baseline_start,
            "baseline_end": baseline_end,
            "band_start_min": band_start_min,
            "band_end_min": band_end_min,
            **as_of_filter.params,
        },
    )
    baseline_by_cell = baseline.set_index("cell_id") if not baseline.empty else baseline
    sites_with_alarm = _sites_with_equipment_alarm(as_of, backend)

    anomalies: list[Anomaly] = []
    for _, row in current.iterrows():
        cell_id = opt_str(row["cell_id"])
        site_id = opt_str(row["site_id"])
        min_cell_avail_pct = opt_float(row["min_cell_avail_pct"])
        avg_dl_volume_gb = opt_float(row["avg_dl_volume_gb"])
        max_ul_noise_rise_db = opt_float(row["max_ul_noise_rise_db"])
        evidence_id = f"detect_anomalies:cell:{cell_id}:{as_of.isoformat()}"
        baseline_volume = (
            opt_float(baseline_by_cell.loc[cell_id, "volume_median"])
            if cell_id is not None and not baseline.empty and cell_id in baseline_by_cell.index
            else None
        )
        if (
            baseline_volume is not None
            and baseline_volume > 0
            and min_cell_avail_pct == 100.0
            and avg_dl_volume_gb is not None
            and avg_dl_volume_gb < SLEEPING_CELL_VOLUME_RATIO * baseline_volume
        ):
            anomalies.append(
                Anomaly(
                    entity_type="cell",
                    entity_id=cell_id,
                    signal="sleeping_cell_volume_ratio",
                    observed_value=avg_dl_volume_gb,
                    baseline_value=baseline_volume,
                    threshold=SLEEPING_CELL_VOLUME_RATIO * baseline_volume,
                    severity="warning",
                    evidence_id=evidence_id,
                )
            )
        if max_ul_noise_rise_db is not None and max_ul_noise_rise_db > UL_NOISE_RISE_HEALTHY_DB:
            anomalies.append(
                Anomaly(
                    entity_type="cell",
                    entity_id=cell_id,
                    signal="ul_noise_rise_db",
                    observed_value=max_ul_noise_rise_db,
                    threshold=UL_NOISE_RISE_HEALTHY_DB,
                    severity="warning",
                    evidence_id=evidence_id,
                )
            )
        if (
            baseline_volume is not None
            and baseline_volume > 0
            and avg_dl_volume_gb is not None
            and avg_dl_volume_gb <= (1 - VOLUME_DROP_RATIO) * baseline_volume
            and site_id in sites_with_alarm
        ):
            anomalies.append(
                Anomaly(
                    entity_type="cell",
                    entity_id=cell_id,
                    signal="traffic_drop_with_alarm",
                    observed_value=avg_dl_volume_gb,
                    baseline_value=baseline_volume,
                    threshold=(1 - VOLUME_DROP_RATIO) * baseline_volume,
                    severity="warning",
                    evidence_id=evidence_id,
                )
            )
    return anomalies


def _transport_anomalies(
    as_of: datetime, lookback_minutes: int, backend: DataBackend
) -> list[Anomaly]:
    """CSR/link-grain anomalies: loss, queue drops, CRC errors, link down.

    `out_queue_drops`/`in_crc_errors` are never exactly zero in normal
    operation (background noise), so they're compared against the same-hour
    7-day baseline median (like every other signal here), not bare
    non-zero. `loss_pct`/link-down use an absolute threshold -- a hard fault
    doesn't need a baseline to be meaningful.

    `out_queue_drops`/`in_crc_errors` anomalies are reported at `severity=
    "info"`, not "warning": confirmed directly against real data for the
    INC-1009 look-alike (17 Oct, expected event load) that queue drops
    legitimately rise 3-20x baseline under heavy load with **no** underlying
    fault (ground truth: "drop rate normal", correct action is monitor-only).
    They still enrich a real incident's `top_symptoms` once `loss_pct`/
    `sess_drop_rate_pct`/etc. has already triggered one, but never trigger an
    incident by themselves -- same "info alone isn't an incident" rule as
    `high_prb`.
    """
    window_start = as_of - timedelta(minutes=lookback_minutes)
    baseline_start = as_of - timedelta(days=DETECTION_BASELINE_LOOKBACK_DAYS)
    baseline_end = as_of - timedelta(days=1)
    band_start_min, band_end_min = _band_minutes(as_of, lookback_minutes)
    as_of_filter = asof.transport_pm_filter(as_of)

    current_sql = f"""
        SELECT node_id, ring_id,
            MAX(loss_pct) AS max_loss_pct,
            SUM(out_queue_drops) AS total_queue_drops,
            SUM(in_crc_errors) AS total_crc_errors,
            MIN(CASE WHEN oper_status = 'up' THEN 1 ELSE 0 END) AS all_up
        FROM {backend.table("fact_transport_5m")}
        WHERE ts_local BETWEEN :window_start AND :as_of
          AND {as_of_filter.where_sql}
        GROUP BY node_id, ring_id
    """
    current = backend.query(current_sql, {"window_start": window_start, **as_of_filter.params})
    if current.empty:
        return []

    baseline_sql = f"""
        WITH daily AS (
            SELECT node_id, CAST(ts_local AS DATE) AS d,
                SUM(out_queue_drops) AS daily_queue_drops, SUM(in_crc_errors) AS daily_crc_errors
            FROM {backend.table("fact_transport_5m")}
            WHERE ts_local BETWEEN :baseline_start AND :baseline_end
              AND (EXTRACT(HOUR FROM ts_local) * 60 + EXTRACT(MINUTE FROM ts_local))
                  BETWEEN :band_start_min AND :band_end_min
              AND {as_of_filter.where_sql}
            GROUP BY node_id, CAST(ts_local AS DATE)
        )
        SELECT node_id,
            PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY daily_queue_drops) AS queue_drops_median,
            PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY daily_crc_errors) AS crc_errors_median
        FROM daily
        GROUP BY node_id
    """
    baseline = backend.query(
        baseline_sql,
        {
            "baseline_start": baseline_start,
            "baseline_end": baseline_end,
            "band_start_min": band_start_min,
            "band_end_min": band_end_min,
            **as_of_filter.params,
        },
    )
    baseline_by_node = baseline.set_index("node_id") if not baseline.empty else baseline

    anomalies: list[Anomaly] = []
    for _, row in current.iterrows():
        node_id = opt_str(row["node_id"])
        ring_id = opt_str(row["ring_id"])
        max_loss_pct = opt_float(row["max_loss_pct"])
        total_queue_drops = opt_float(row["total_queue_drops"]) or 0.0
        total_crc_errors = opt_float(row["total_crc_errors"]) or 0.0
        all_up = opt_float(row["all_up"])
        node_baseline = (
            baseline_by_node.loc[node_id]
            if not baseline.empty and node_id in baseline_by_node.index
            else None
        )
        queue_drops_baseline = _baseline_value(node_baseline, "queue_drops_median") or 0.0
        crc_errors_baseline = _baseline_value(node_baseline, "crc_errors_median") or 0.0
        evidence_id = f"detect_anomalies:csr:{node_id}:{as_of.isoformat()}"
        if max_loss_pct is not None and max_loss_pct >= DEGRADED_LOSS_FLOOR_PCT:
            anomalies.append(
                Anomaly(
                    entity_type="csr",
                    entity_id=node_id,
                    ring_id=ring_id,
                    signal="loss_pct",
                    observed_value=max_loss_pct,
                    threshold=DEGRADED_LOSS_FLOOR_PCT,
                    severity="critical"
                    if max_loss_pct >= DEGRADED_LOSS_FLOOR_PCT * 10
                    else "warning",
                    evidence_id=evidence_id,
                )
            )
        if total_queue_drops > 0 and total_queue_drops > max(
            queue_drops_baseline * TRANSPORT_COUNTER_ANOMALY_MULTIPLIER, 1.0
        ):
            anomalies.append(
                Anomaly(
                    entity_type="csr",
                    entity_id=node_id,
                    ring_id=ring_id,
                    signal="out_queue_drops",
                    observed_value=total_queue_drops,
                    baseline_value=queue_drops_baseline,
                    threshold=queue_drops_baseline * TRANSPORT_COUNTER_ANOMALY_MULTIPLIER,
                    severity="info",
                    evidence_id=evidence_id,
                )
            )
        if total_crc_errors > 0 and total_crc_errors > max(
            crc_errors_baseline * TRANSPORT_COUNTER_ANOMALY_MULTIPLIER, 1.0
        ):
            anomalies.append(
                Anomaly(
                    entity_type="csr",
                    entity_id=node_id,
                    ring_id=ring_id,
                    signal="in_crc_errors",
                    observed_value=total_crc_errors,
                    baseline_value=crc_errors_baseline,
                    threshold=crc_errors_baseline * TRANSPORT_COUNTER_ANOMALY_MULTIPLIER,
                    severity="info",
                    evidence_id=evidence_id,
                )
            )
        if all_up == 0:
            anomalies.append(
                Anomaly(
                    entity_type="csr",
                    entity_id=node_id,
                    ring_id=ring_id,
                    signal="link_down",
                    observed_value=0.0,
                    threshold=1.0,
                    severity="critical",
                    evidence_id=evidence_id,
                )
            )
    return anomalies


class DetectAnomaliesArgs(BaseModel):
    """Input schema for `detect_anomalies`."""

    as_of: datetime
    lookback_minutes: int = DEFAULT_DETECTION_LOOKBACK_MINUTES


class GroupIncidentsArgs(BaseModel):
    """Input schema for `group_incidents`."""

    anomalies: list[Anomaly]
    as_of: datetime


def detect_anomalies(
    as_of: datetime,
    lookback_minutes: int = DEFAULT_DETECTION_LOOKBACK_MINUTES,
    backend: DataBackend | None = None,
) -> list[Anomaly]:
    """Detect every site/cell/CSR KPI reading outside its healthy range at `as_of`.

    Step 1: site-grain signals (drop rate, HO/RRC success, availability,
        high-PRB-alone info) -- current window vs. absolute thresholds and a
        same-hour-of-day 7-day baseline median.
    Step 2: cell-grain signals (sleeping cell, UL noise) -- same comparison.
    Step 3: CSR/link-grain signals (loss, queue drops, CRC errors, link
        down) -- absolute thresholds only (no baseline needed for a hard
        fault like link-down).

    Args:
        as_of: Replay clock; no data after this instant is read.
        lookback_minutes: Width of the "current" window, ending at `as_of`.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        Every anomaly found, in no particular order (see `group_incidents`
        for clustering).
    """
    backend = backend or get_backend()
    anomalies = (
        _site_kpi_anomalies(as_of, lookback_minutes, backend)
        + _cell_anomalies(as_of, lookback_minutes, backend)
        + _transport_anomalies(as_of, lookback_minutes, backend)
    )
    logger.info(
        "detect_anomalies complete",
        extra={
            "as_of": as_of,
            "lookback_minutes": lookback_minutes,
            "anomaly_count": len(anomalies),
        },
    )
    return anomalies


def _resolve_site_rings(site_ids: Sequence[str], backend: DataBackend) -> dict[str, str]:
    """Site id -> ring id, via `dim_site`."""
    if not site_ids:
        return {}
    where_sql, params = dialect.in_clause("site_id", site_ids, "site")
    df = backend.query(
        f"SELECT site_id, ring_id FROM {backend.table('dim_site')} WHERE {where_sql}", params
    )
    return dict(zip(df["site_id"], df["ring_id"], strict=True))


def _resolve_cell_sites_and_rings(
    cell_ids: Sequence[str], backend: DataBackend
) -> tuple[dict[str, str], dict[str, str]]:
    """Cell id -> (site id, ring id), via `dim_cell` joined to `dim_site`."""
    if not cell_ids:
        return {}, {}
    where_sql, params = dialect.in_clause("cell_id", cell_ids, "cell")
    df = backend.query(
        f"""
        SELECT c.cell_id, c.site_id, s.ring_id
        FROM {backend.table("dim_cell")} c
        JOIN {backend.table("dim_site")} s ON c.site_id = s.site_id
        WHERE {where_sql}
        """,
        params,
    )
    return (
        dict(zip(df["cell_id"], df["site_id"], strict=True)),
        dict(zip(df["cell_id"], df["ring_id"], strict=True)),
    )


def group_incidents(
    anomalies: list[Anomaly], as_of: datetime, backend: DataBackend | None = None
) -> tuple[list[CandidateIncident], list[dict[str, object]]]:
    """Cluster anomalies by ring into candidate incidents.

    A ring whose anomalies are all `severity="info"` (`high_prb`, or
    `out_queue_drops`/`in_crc_errors` with no accompanying real-fault signal)
    is reported as an informational entry, not a candidate incident --
    "looks like capacity" alone is never enough (the INC-1009 look-alike).

    If real (non-info) anomalies span `MARKET_WIDE_RING_THRESHOLD` or more
    distinct rings at this same `as_of` snapshot, every ring-scoped incident
    is merged into a single `scope="market"` incident instead of reporting
    one per ring -- a core-domain fault (e.g. an AMF pool overload) shows up
    as the *same* KPI symptom spread across most of the network, not a
    ring-local one (confirmed against real data: INC-1010's RRC-setup-
    success drop lands on all 5 of 5 rings at once). This is a deliberately
    simple "merge everything currently anomalous" rule, not a root-cause-
    aware split -- documented scope choice, not a claim that two unrelated
    faults could never coincide.

    Args:
        anomalies: The output of `detect_anomalies`.
        as_of: The replay clock the anomalies were detected at (used as
            every candidate incident's `start_local`).
        backend: Data backend to query (to resolve site/cell -> ring).
            Defaults to `get_backend()`.

    Returns:
        `(incidents, informational)` -- `informational` is a list of plain
        dicts (`ring_id`/`site_ids`/`note`), not full `CandidateIncident`s,
        since they are explicitly *not* incidents.
    """
    backend = backend or get_backend()
    site_ids = sorted(
        {a.entity_id for a in anomalies if a.entity_type == "site" and a.entity_id is not None}
    )
    cell_ids = sorted(
        {a.entity_id for a in anomalies if a.entity_type == "cell" and a.entity_id is not None}
    )
    site_to_ring = _resolve_site_rings(site_ids, backend)
    cell_to_site, cell_to_ring = _resolve_cell_sites_and_rings(cell_ids, backend)

    def _ring_and_site(anomaly: Anomaly) -> tuple[str | None, str | None]:
        if anomaly.entity_type == "csr":
            return anomaly.ring_id, None
        entity_id = anomaly.entity_id
        if entity_id is None:
            return None, None
        if anomaly.entity_type == "cell":
            return cell_to_ring.get(entity_id), cell_to_site.get(entity_id)
        return site_to_ring.get(entity_id), entity_id

    by_ring: dict[str, list[Anomaly]] = {}
    site_ids_by_ring: dict[str, set[str]] = {}
    for anomaly in anomalies:
        ring_id, resolved_site_id = _ring_and_site(anomaly)
        key = ring_id if ring_id is not None else f"unscoped:{anomaly.entity_id}"
        by_ring.setdefault(key, []).append(anomaly)
        if resolved_site_id:
            site_ids_by_ring.setdefault(key, set()).add(resolved_site_id)

    incidents: list[CandidateIncident] = []
    informational: list[dict[str, object]] = []
    for ring_key, group in sorted(by_ring.items()):
        non_info = [a for a in group if a.severity != "info"]
        site_ids_for_group = sorted(site_ids_by_ring.get(ring_key, set()))
        if not non_info:
            informational.append(
                {
                    "ring_id": ring_key,
                    "site_ids": site_ids_for_group,
                    "note": "high PRB/queue-drops alone, no real-fault signal -- not an incident",
                }
            )
            continue

        severity: Literal["warning", "critical"] = (
            "critical" if any(a.severity == "critical" for a in non_info) else "warning"
        )
        symptom_counts: dict[str, int] = {}
        for a in non_info:
            symptom_counts[a.signal] = symptom_counts.get(a.signal, 0) + 1
        top_symptoms = sorted(symptom_counts, key=lambda s: symptom_counts[s], reverse=True)[:3]

        incidents.append(
            CandidateIncident(
                incident_id=f"CAND-{ring_key}-{as_of:%Y%m%dT%H%M}",
                start_local=as_of,
                ring_id=None if ring_key.startswith("unscoped:") else ring_key,
                site_ids=site_ids_for_group,
                top_symptoms=top_symptoms,
                severity=severity,
                anomalies=group,
            )
        )

    ring_scoped = [i for i in incidents if i.ring_id is not None]
    distinct_rings = sorted({i.ring_id for i in ring_scoped if i.ring_id is not None})
    if len(distinct_rings) >= MARKET_WIDE_RING_THRESHOLD:
        unscoped = [i for i in incidents if i.ring_id is None]
        merged_site_ids = sorted({s for i in ring_scoped for s in i.site_ids})
        merged_anomalies = [a for i in ring_scoped for a in i.anomalies]
        symptom_counts = {}
        for a in merged_anomalies:
            symptom_counts[a.signal] = symptom_counts.get(a.signal, 0) + 1
        top_symptoms = sorted(symptom_counts, key=lambda s: symptom_counts[s], reverse=True)[:3]
        market_severity: Literal["warning", "critical"] = (
            "critical" if any(i.severity == "critical" for i in ring_scoped) else "warning"
        )
        core_result = get_core_alarms(as_of, backend=backend)
        incidents = [
            *unscoped,
            CandidateIncident(
                incident_id=f"CAND-MARKET-{as_of:%Y%m%dT%H%M}",
                start_local=as_of,
                ring_id=None,
                site_ids=merged_site_ids,
                top_symptoms=top_symptoms,
                severity=market_severity,
                anomalies=merged_anomalies,
                scope="market",
                rings=distinct_rings,
                core_evidence=core_result.evidence,
            ),
        ]
    return incidents, informational
