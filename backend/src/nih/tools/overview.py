"""Network Overview page data: KPI cards, the 24h trend series, and site map points.

Where this sits in the flow:
    nih_gold.mart_network_health_15m -> [this module] -> nih.api.routers.overview
    (`GET /api/overview`) -> the portal's Overview page (M7).

What it does:
    Three as_of-safe, read-only functions over the dense per-site-per-15-min
    health mart: `get_kpi_summary` (market-wide counts and averages at the
    latest visible interval), `get_trend_series` (market-wide drop%/loss%
    averaged per interval over a lookback window), and `get_site_points`
    (one row per site at its latest visible interval, with a derived health
    status for map colouring).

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

logger = logging.getLogger(__name__)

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
