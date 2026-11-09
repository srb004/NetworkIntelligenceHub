"""Network Overview page data: KPI cards, the 24h trend series, and site map points.

Where this sits in the flow:
    nih_gold.mart_network_health_15m -> [this module] -> nih.api.routers.overview
    (`GET /api/overview`) -> the portal's Overview page (M7).

What it does:
    Four as_of-safe, read-only functions over the dense per-site-per-15-min
    health mart: `get_kpi_summary` (market-wide counts and averages at the
    latest visible interval), `get_kpi_history` (per-KPI 6h sparkline + same-
    hour-yesterday baseline, for the Overview KPI cards), `get_trend_series`
    (market-wide drop%/loss% averaged per interval over a lookback window),
    and `get_site_points` (one row per site at its latest visible interval,
    with a derived health status for map colouring).

Key domain notes:
    - Every query filters `ts_local <= :as_of` -- the mart is already dense
      and gap-flagged (M2-B), so "latest visible interval" is simply the max
      `ts_local` not after `as_of`, found with a window function rather than
      a second round trip.
    - Counters are aggregated before ratios are computed (never average a
      percentage column directly) -- `get_kpi_summary`/`get_trend_series`
      both do a traffic-weighted average of `*_pct` columns using
      `dl_volume_gb` as the weight, the nearest available proxy for a true
      underlying-counter aggregation at this mart's grain (it has no raw
      attempt/success counters, only pre-computed ratios).
    - `is_gap` rows (per `fact_*`'s own convention) are excluded so a data gap
      never reads as a false 0%/healthy reading.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta

import pandas as pd
from pydantic import BaseModel

from nih.config.constants import (
    DEGRADED_LOSS_FLOOR_PCT,
    SESS_DROP_RATE_HEALTHY_PCT,
    SITE_HEALTH_CRITICAL_DROP_MULTIPLIER,
    SITE_HEALTH_CRITICAL_LOSS_MULTIPLIER,
    SITE_HEALTH_DEGRADED_LOSS_MULTIPLIER,
)
from nih.data.base import DataBackend
from nih.data.errors import DataUnavailableError
from nih.data.factory import get_backend
from nih.tools.detect import detect_anomalies, group_incidents

logger = logging.getLogger(__name__)

# Sparkline width for the Overview KPI cards: a trailing 6h, sampled hourly
# (7 points inclusive of `as_of`'s own hour).
_SPARKLINE_LOOKBACK_HOURS = 6
_YESTERDAY_LOOKBACK_HOURS = 24

HealthStatus = str  # "healthy" | "degraded" | "critical"


class KpiSummary(BaseModel):
    """Market-wide KPI cards for the Overview page, at the latest visible interval."""

    as_of: datetime
    latest_interval: datetime | None
    open_incidents: int
    degraded_sites: int
    total_sites: int
    active_alarms: int
    root_cause_groups: int
    avg_drop_pct: float | None
    avg_loss_pct: float | None


class KpiHistory(BaseModel):
    """Per-KPI sparkline + day-over-day baseline for the Overview page's KPI cards.

    Each `*_sparkline` is 7 hourly samples, oldest first, ending at `as_of`'s own
    hour. Each `yesterday_*` is the same KPI sampled at `as_of` minus 24h, the
    baseline the UI computes a "vs same hour yesterday" delta against.
    """

    open_incidents_sparkline: list[int]
    degraded_sites_sparkline: list[int]
    active_alarms_sparkline: list[int]
    avg_drop_pct_sparkline: list[float | None]
    avg_loss_pct_sparkline: list[float | None]
    yesterday_open_incidents: int
    yesterday_degraded_sites: int
    yesterday_active_alarms: int
    yesterday_avg_drop_pct: float | None
    yesterday_avg_loss_pct: float | None


class TrendPoint(BaseModel):
    """One 15-min interval's market-wide drop%/loss%, for the Overview trend chart."""

    ts_local: datetime
    avg_drop_pct: float | None
    avg_loss_pct: float | None


class SitePoint(BaseModel):
    """One site's latest visible reading, for the Overview map."""

    site_id: str
    ring_id: str | None
    latitude: float | None
    longitude: float | None
    health: HealthStatus
    drop_pct: float | None
    loss_pct: float | None
    alarm_count_total: int


# Columns pulled from mart_network_health_15m for every query in this module.
_MART_COLUMNS = (
    "site_id, ts_local, ring_id, latitude, longitude, sess_drop_rate_pct, "
    "csr_uplink_loss_pct, dl_volume_gb, alarm_count_critical, alarm_count_major, "
    "alarm_count_minor, alarm_count_warning, alarm_count_total"
)


def _latest_rows_per_site(as_of: datetime, backend: DataBackend) -> pd.DataFrame:
    """Each site's single latest non-gap row at or before `as_of`."""
    try:
        table = backend.table("mart_network_health_15m")
        sql = f"""
        WITH ranked AS (
            SELECT {_MART_COLUMNS},
                ROW_NUMBER() OVER (PARTITION BY site_id ORDER BY ts_local DESC) AS rn
            FROM {table}
            WHERE ts_local <= :as_of AND gap_flag = FALSE
        )
        SELECT * FROM ranked WHERE rn = 1
        """
        df = backend.query(sql, {"as_of": as_of})
    except DataUnavailableError:
        logger.warning("mart_network_health_15m unavailable", extra={"as_of": as_of})
        return pd.DataFrame()
    return df.drop(columns=["rn"])


def _site_health(row: pd.Series) -> HealthStatus:
    """Derive one site's map/KPI health status from its latest reading.

    A documented judgment call for overview colouring (see
    `SITE_HEALTH_*_MULTIPLIER` in `nih.config.constants`), not a sourced
    action-catalog threshold.
    """
    loss = row["csr_uplink_loss_pct"]
    drop = row["sess_drop_rate_pct"]
    critical_alarms = row["alarm_count_critical"]
    any_alarm = row["alarm_count_total"] > 0

    loss_critical = loss is not None and loss >= DEGRADED_LOSS_FLOOR_PCT * (
        SITE_HEALTH_CRITICAL_LOSS_MULTIPLIER
    )
    drop_critical = drop is not None and drop >= SESS_DROP_RATE_HEALTHY_PCT * (
        SITE_HEALTH_CRITICAL_DROP_MULTIPLIER
    )
    if critical_alarms > 0 or loss_critical or drop_critical:
        return "critical"

    loss_degraded = loss is not None and loss >= DEGRADED_LOSS_FLOOR_PCT * (
        SITE_HEALTH_DEGRADED_LOSS_MULTIPLIER
    )
    drop_degraded = drop is not None and drop >= SESS_DROP_RATE_HEALTHY_PCT
    if any_alarm or loss_degraded or drop_degraded:
        return "degraded"
    return "healthy"


def get_site_points(as_of: datetime, backend: DataBackend | None = None) -> list[SitePoint]:
    """Every site's latest visible reading, for the Overview map.

    Args:
        as_of: Replay clock; no data after this instant is read.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        One `SitePoint` per site with a non-gap reading at or before `as_of`.
    """
    backend = backend or get_backend()
    df = _latest_rows_per_site(as_of, backend)
    points: list[SitePoint] = []
    for _, row in df.iterrows():
        points.append(
            SitePoint(
                site_id=row["site_id"],
                ring_id=row["ring_id"],
                latitude=row["latitude"],
                longitude=row["longitude"],
                health=_site_health(row),
                drop_pct=row["sess_drop_rate_pct"],
                loss_pct=row["csr_uplink_loss_pct"],
                alarm_count_total=int(row["alarm_count_total"] or 0),
            )
        )
    return points


def get_trend_series(
    as_of: datetime, window_hours: float = 24.0, backend: DataBackend | None = None
) -> list[TrendPoint]:
    """Market-wide drop%/loss% per 15-min interval over the trailing `window_hours`.

    Args:
        as_of: Replay clock; no data after this instant is read.
        window_hours: Width of the lookback window, ending at `as_of`.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        One `TrendPoint` per interval with at least one non-gap site row,
        oldest first.
    """
    backend = backend or get_backend()
    start = as_of - timedelta(hours=window_hours)
    try:
        table = backend.table("mart_network_health_15m")
        sql = f"""
        SELECT
            ts_local,
            SUM(sess_drop_rate_pct * dl_volume_gb) / NULLIF(SUM(dl_volume_gb), 0) AS avg_drop_pct,
            SUM(csr_uplink_loss_pct * dl_volume_gb) / NULLIF(SUM(dl_volume_gb), 0) AS avg_loss_pct
        FROM {table}
        WHERE ts_local > :start AND ts_local <= :as_of AND gap_flag = FALSE
        GROUP BY ts_local
        ORDER BY ts_local
        """
        df = backend.query(sql, {"start": start, "as_of": as_of})
    except DataUnavailableError:
        logger.warning("mart_network_health_15m unavailable", extra={"as_of": as_of})
        return []
    return [
        TrendPoint(
            ts_local=r["ts_local"], avg_drop_pct=r["avg_drop_pct"], avg_loss_pct=r["avg_loss_pct"]
        )
        for _, r in df.iterrows()
    ]


def get_kpi_summary(
    as_of: datetime,
    open_incidents: int,
    root_cause_groups: int,
    backend: DataBackend | None = None,
) -> KpiSummary:
    """Market-wide KPI cards: incidents/degraded-site counts plus traffic-weighted averages.

    `open_incidents`/`root_cause_groups` are passed in rather than recomputed
    here (the Overview route already calls `detect_anomalies`/
    `group_incidents` for `GET /api/incidents` and reuses that result --
    see `nih.api.routers.overview`).

    Args:
        as_of: Replay clock; no data after this instant is read.
        open_incidents: Count of non-informational candidate incidents
            (from `nih.tools.detect.group_incidents`).
        root_cause_groups: Same count, surfaced separately so the UI can
            show "N alarms -> M root-cause groups" (noise reduction).
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        The `KpiSummary` for the Overview page's KPI cards.
    """
    backend = backend or get_backend()
    df = _latest_rows_per_site(as_of, backend)
    if df.empty:
        return KpiSummary(
            as_of=as_of,
            latest_interval=None,
            open_incidents=open_incidents,
            degraded_sites=0,
            total_sites=0,
            active_alarms=0,
            root_cause_groups=root_cause_groups,
            avg_drop_pct=None,
            avg_loss_pct=None,
        )

    degraded_sites = int((df.apply(_site_health, axis=1) != "healthy").sum())
    active_alarms = int(df["alarm_count_total"].sum())
    total_volume = df["dl_volume_gb"].sum()
    avg_drop_pct = (
        float((df["sess_drop_rate_pct"] * df["dl_volume_gb"]).sum() / total_volume)
        if total_volume
        else None
    )
    avg_loss_pct = (
        float((df["csr_uplink_loss_pct"] * df["dl_volume_gb"]).sum() / total_volume)
        if total_volume
        else None
    )
    return KpiSummary(
        as_of=as_of,
        latest_interval=df["ts_local"].max(),
        open_incidents=open_incidents,
        degraded_sites=degraded_sites,
        total_sites=len(df),
        active_alarms=active_alarms,
        root_cause_groups=root_cause_groups,
        avg_drop_pct=avg_drop_pct,
        avg_loss_pct=avg_loss_pct,
    )


_KpiSnapshot = tuple[int, int, int, float | None, float | None]


def _kpi_snapshot_at(ts: datetime, backend: DataBackend) -> _KpiSnapshot:
    """One timestamp's (open_incidents, degraded_sites, active_alarms, avg_drop_pct, avg_loss_pct).

    Shared by `get_kpi_history`'s sparkline and yesterday-baseline samples --
    re-derives each count the same way `get_kpi_summary` does for the live
    reading, plus a fresh `detect_anomalies`/`group_incidents` pass (the same
    functions `nih.api.routers.overview` already calls) for `open_incidents`,
    since that count isn't carried in the mart itself.
    """
    anomalies = detect_anomalies(ts, backend=backend)
    incidents, _informational = group_incidents(anomalies, ts, backend=backend)
    df = _latest_rows_per_site(ts, backend)
    if df.empty:
        return len(incidents), 0, 0, None, None

    degraded_sites = int((df.apply(_site_health, axis=1) != "healthy").sum())
    active_alarms = int(df["alarm_count_total"].sum())
    total_volume = df["dl_volume_gb"].sum()
    avg_drop_pct = (
        float((df["sess_drop_rate_pct"] * df["dl_volume_gb"]).sum() / total_volume)
        if total_volume
        else None
    )
    avg_loss_pct = (
        float((df["csr_uplink_loss_pct"] * df["dl_volume_gb"]).sum() / total_volume)
        if total_volume
        else None
    )
    return len(incidents), degraded_sites, active_alarms, avg_drop_pct, avg_loss_pct


def get_kpi_history(as_of: datetime, backend: DataBackend | None = None) -> KpiHistory:
    """Per-hour KPI history for the Overview page's sparklines and day-over-day deltas.

    Samples `_kpi_snapshot_at` at 7 hourly timestamps trailing `as_of` (oldest
    first, for the sparkline) plus one more 24h back (the "same hour
    yesterday" delta baseline the UI computes its ▲/▼ arrows against).

    Re-running anomaly detection at 8 timestamps per request is a deliberate
    simplicity trade-off sized for this demo's data volume -- not a caching
    strategy a production deployment would want.

    Args:
        as_of: Replay clock; no data after this instant is read at any
            sampled timestamp.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        The `KpiHistory` for the Overview page's KPI cards.
    """
    backend = backend or get_backend()
    hours = range(_SPARKLINE_LOOKBACK_HOURS, -1, -1)
    hourly_timestamps = [as_of - timedelta(hours=h) for h in hours]
    samples = [_kpi_snapshot_at(ts, backend) for ts in hourly_timestamps]
    yesterday = _kpi_snapshot_at(as_of - timedelta(hours=_YESTERDAY_LOOKBACK_HOURS), backend)

    return KpiHistory(
        open_incidents_sparkline=[s[0] for s in samples],
        degraded_sites_sparkline=[s[1] for s in samples],
        active_alarms_sparkline=[s[2] for s in samples],
        avg_drop_pct_sparkline=[s[3] for s in samples],
        avg_loss_pct_sparkline=[s[4] for s in samples],
        yesterday_open_incidents=yesterday[0],
        yesterday_degraded_sites=yesterday[1],
        yesterday_active_alarms=yesterday[2],
        yesterday_avg_drop_pct=yesterday[3],
        yesterday_avg_loss_pct=yesterday[4],
    )
