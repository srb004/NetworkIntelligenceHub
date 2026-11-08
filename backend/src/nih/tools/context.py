"""Event, weather, and power-status evidence tools.

Where this sits in the flow:
    nih_gold.{fact_events_context,fact_alarms} / nih_silver.ctx_weather_hourly
    -> [this module] -> event_context_agent / power_weather_agent
    (LangGraph nodes, M5).

What it does:
    Provides read-only, as_of-safe functions for the event calendar near a
    site, observed weather alerts, and a site's power backup/alarm status.

Key domain notes:
    - The event calendar (`fact_events_context`) has no as_of row filter --
      it is always visible, scheduled/past alike (CLAUDE.md's "calendar
      visible always" rule). There is no separate weather-forecast table in
      this dataset (confirmed against the bronze CSV headers): the only
      weather table, `ctx_weather_hourly`, carries observed actuals and IS
      as_of-gated via `nih.tools.asof.weather_observed_filter`.
"""

from __future__ import annotations

import logging
from datetime import datetime

from pydantic import BaseModel

from nih.config.constants import DEFAULT_EVIDENCE_WINDOW_HOURS, POWER_ALARM_NE_TYPE
from nih.data.base import DataBackend
from nih.data.errors import DataUnavailableError
from nih.data.factory import get_backend
from nih.tools import asof
from nih.tools.evidence import TimeWindow, ToolResult, empty_result_with_warning, make_evidence

logger = logging.getLogger(__name__)


class GetEventsArgs(BaseModel):
    """Input schema for `get_events`."""

    as_of: datetime
    window: TimeWindow | None = None
    site_id: str | None = None
    ring_id: str | None = None


def get_events(
    as_of: datetime,
    window: TimeWindow | None = None,
    site_id: str | None = None,
    ring_id: str | None = None,
    backend: DataBackend | None = None,
) -> ToolResult:
    """Venue-proximate events overlapping `window` (calendar -- always visible).

    Args:
        as_of: Replay clock (used only to default `window`; the calendar
            itself is never as_of-filtered).
        window: Time range to overlap; defaults to the 4 hours before `as_of`.
        site_id: Restrict to events proximate to this site, if given.
        ring_id: Restrict to events proximate to sites on this ring, if given.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        A `ToolResult` with one `Evidence` of matching (event, site) pairs.
    """
    backend = backend or get_backend()
    window = window or asof.default_window(as_of, DEFAULT_EVIDENCE_WINDOW_HOURS)

    scope_clause = "1=1"
    scope_params: dict[str, object] = {}
    if site_id:
        scope_clause, scope_params = "site_id = :site_id", {"site_id": site_id}
    elif ring_id:
        scope_clause, scope_params = "ring_id = :ring_id", {"ring_id": ring_id}

    sql = f"""
        SELECT event_id, venue_id, event_type, event_name, expected_attendance,
               actual_attendance, start_local, end_local, venue_name, site_id, ring_id,
               distance_km, weather_alert_during_event
        FROM {backend.table("fact_events_context")}
        WHERE {scope_clause}
          AND start_local <= :window_end AND end_local >= :window_start
        ORDER BY start_local
    """
    params = {**scope_params, "window_start": window.start, "window_end": window.end}

    try:
        df = backend.query(sql, params)
    except DataUnavailableError as exc:
        return empty_result_with_warning(str(exc))

    if df.empty:
        return empty_result_with_warning(f"no events found overlapping {window.start}-{window.end}")

    summary = f"{len(df)} event(s) overlapping {window.start:%d %b %H:%M}-{window.end:%H:%M}"
    evidence = make_evidence(
        evidence_id=f"get_events:{site_id or ring_id or 'all'}:{as_of.isoformat()}",
        tool_name="get_events",
        title="Events near this cluster",
        summary=summary,
        df=df,
        source_tables=["fact_events_context"],
        as_of=as_of,
        time_window=window,
        query_id="Q06",
    )
    return ToolResult(evidence=[evidence])


class GetWeatherAlertsArgs(BaseModel):
    """Input schema for `get_weather_alerts`."""

    as_of: datetime
    window: TimeWindow | None = None
    weather_zone: str | None = None
    site_id: str | None = None


def get_weather_alerts(
    as_of: datetime,
    window: TimeWindow | None = None,
    weather_zone: str | None = None,
    site_id: str | None = None,
    backend: DataBackend | None = None,
) -> ToolResult:
    """Observed weather alerts in a zone (or a site's zone) over `window`.

    Args:
        as_of: Replay clock; no data after this instant is read (observed
            weather is as_of-gated -- there is no separate forecast table).
        window: Time range to cover; defaults to the 4 hours before `as_of`.
        weather_zone: Restrict to this zone. Mutually exclusive with `site_id`.
        site_id: Resolve this site's zone and restrict to it. Mutually
            exclusive with `weather_zone`.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        A `ToolResult` with one `Evidence` of hours with a non-null `active_alert`.
    """
    backend = backend or get_backend()
    window = window or asof.default_window(as_of, DEFAULT_EVIDENCE_WINDOW_HOURS)

    zone = weather_zone
    if site_id and not zone:
        zone_df = backend.query(
            f"SELECT weather_zone FROM {backend.table('dim_site')} WHERE site_id = :site_id",
            {"site_id": site_id},
        )
        if zone_df.empty:
            return empty_result_with_warning(f"no site found with id {site_id}")
        zone = zone_df.iloc[0]["weather_zone"]

    scope_clause = "1=1"
    scope_params: dict[str, object] = {}
    if zone:
        scope_clause, scope_params = "weather_zone = :weather_zone", {"weather_zone": zone}

    visibility = asof.weather_observed_filter(as_of)
    sql = f"""
        SELECT weather_zone, ts_local, temp_f, precip_in, wind_mph, gust_mph, active_alert
        FROM {backend.table("ctx_weather_hourly")}
        WHERE {scope_clause}
          AND ts_local BETWEEN :t0 AND :t1
          AND active_alert IS NOT NULL
          AND {visibility.where_sql}
        ORDER BY ts_local
    """
    params = {**scope_params, "t0": window.start, "t1": window.end, **visibility.params}

    try:
        df = backend.query(sql, params)
    except DataUnavailableError as exc:
        return empty_result_with_warning(str(exc))

    if df.empty:
        return empty_result_with_warning(
            f"no weather alerts visible for {zone or 'any zone'} in {window.start}-{window.end}"
        )

    alerts = ", ".join(sorted(df["active_alert"].dropna().unique()))
    summary = f"{zone or 'all zones'}: {len(df)} alert hour(s) ({alerts})"
    evidence = make_evidence(
        evidence_id=f"get_weather_alerts:{zone or 'all'}:{as_of.isoformat()}",
        tool_name="get_weather_alerts",
        title=f"Weather alerts for {zone or 'all zones'}",
        summary=summary,
        df=df,
        source_tables=["ctx_weather_hourly"],
        as_of=as_of,
        time_window=window,
        query_id="Q07",
    )
    return ToolResult(evidence=[evidence])


class GetPowerStatusArgs(BaseModel):
    """Input schema for `get_power_status`."""

    site_id: str
    as_of: datetime


def get_power_status(
    site_id: str, as_of: datetime, backend: DataBackend | None = None
) -> ToolResult:
    """A site's power backup type plus any currently-active power alarm.

    Args:
        site_id: Site to check.
        as_of: Replay clock; no data after this instant is read.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        A `ToolResult` with two `Evidence` items: the site's static power
        backup attribute, and any active `SITE_POWER` alarm.
    """
    backend = backend or get_backend()
    site_df = backend.query(
        f"SELECT site_id, power_backup FROM {backend.table('dim_site')} WHERE site_id = :site_id",
        {"site_id": site_id},
    )
    if site_df.empty:
        return empty_result_with_warning(f"no site found with id {site_id}")

    as_of_utc = asof.as_of_to_utc(as_of)
    visibility = asof.alarms_filter(as_of_utc)
    alarm_sql = f"""
        SELECT alarm_id, event_time_utc, event_time_local, cleared_time_utc, cleared_time_local,
               specific_problem, perceived_severity, additional_text
        FROM {backend.table("fact_alarms")}
        WHERE site_id = :site_id
          AND ne_type = :ne_type
          AND {visibility.where_sql}
          AND (cleared_time_utc IS NULL OR cleared_time_utc > :as_of_utc)
    """
    alarm_params = {"site_id": site_id, "ne_type": POWER_ALARM_NE_TYPE, **visibility.params}
    alarms_df = backend.query(alarm_sql, alarm_params)
    alarms_df = asof.mask_alarm_cleared_time(alarms_df, as_of_utc)

    backup = site_df.iloc[0]["power_backup"]
    evidence = [
        make_evidence(
            evidence_id=f"get_power_status:backup:{site_id}:{as_of.isoformat()}",
            tool_name="get_power_status",
            title=f"Power backup for {site_id}",
            summary=f"{site_id}: power backup = {backup}",
            df=site_df,
            source_tables=["dim_site"],
            as_of=as_of,
        ),
    ]
    if not alarms_df.empty:
        evidence.append(
            make_evidence(
                evidence_id=f"get_power_status:alarms:{site_id}:{as_of.isoformat()}",
                tool_name="get_power_status",
                title=f"Active power alarms for {site_id}",
                summary=f"{site_id}: {len(alarms_df)} active power alarm(s)",
                df=alarms_df,
                source_tables=["fact_alarms"],
                as_of=as_of,
                verdict="supports",
            )
        )
    return ToolResult(evidence=evidence)
