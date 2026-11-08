"""Fault-management (alarm) evidence tools.

Where this sits in the flow:
    nih_gold.fact_alarms -> [this module] -> every domain agent (M5) that
    needs "is there an open alarm here" or "what's the noise right now".

What it does:
    Provides read-only, as_of-safe functions for currently-active alarms on a
    site/ring, and a grouped alarm-storm summary over a window.

Key domain notes:
    - `fm_alarms` is UTC-native (the only UTC table); every bind parameter
      and masking rule here operates in UTC via `nih.tools.asof.as_of_to_utc`.
    - "Active" means raised at/before `as_of` and not yet cleared as of
      `as_of` -- `nih.tools.asof.mask_alarm_cleared_time` additionally hides
      `cleared_time_*` whenever the alarm *does* clear, just after `as_of`
      (it still shows as active; it just doesn't leak the future clear time).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from datetime import datetime

from pydantic import BaseModel

from nih.config.constants import DEFAULT_EVIDENCE_WINDOW_HOURS
from nih.data import dialect
from nih.data.base import DataBackend
from nih.data.errors import DataUnavailableError
from nih.data.factory import get_backend
from nih.tools import asof
from nih.tools.evidence import TimeWindow, ToolResult, empty_result_with_warning, make_evidence

logger = logging.getLogger(__name__)

_ALARM_COLUMNS_SQL = """
    alarm_id, event_time_utc, event_time_local, cleared_time_utc, cleared_time_local,
    ne_type, ne_id, site_id, ring_id, managed_object, event_type, probable_cause,
    specific_problem, perceived_severity, additional_text, maintenance_flag,
    ack_state, correlated_ticket_id
"""


class GetActiveAlarmsArgs(BaseModel):
    """Input schema for `get_active_alarms`. Exactly one of `site_ids`/`ring_id` is set."""

    site_ids: list[str] | None = None
    ring_id: str | None = None
    as_of: datetime


def get_active_alarms(
    as_of: datetime,
    site_ids: Sequence[str] | None = None,
    ring_id: str | None = None,
    backend: DataBackend | None = None,
) -> ToolResult:
    """Alarms that are currently active (raised, not yet cleared) at `as_of`.

    Args:
        as_of: Replay clock, as a naive local datetime.
        site_ids: Sites to check. Mutually exclusive with `ring_id`.
        ring_id: Ring to check every site on. Mutually exclusive with `site_ids`.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        A `ToolResult` with one `Evidence` of currently-active alarms.

    Raises:
        ValueError: If neither or both of `site_ids`/`ring_id` are given.
    """
    start = time.monotonic()
    backend = backend or get_backend()
    as_of_utc = asof.as_of_to_utc(as_of)

    if bool(site_ids) == bool(ring_id):
        raise ValueError("get_active_alarms requires exactly one of site_ids or ring_id")

    if site_ids:
        scope_clause, scope_params = dialect.in_clause("site_id", site_ids, "site")
        scope_desc = f"sites {', '.join(site_ids)}"
    else:
        scope_clause, scope_params = "ring_id = :ring_id", {"ring_id": ring_id}
        scope_desc = f"ring {ring_id}"

    visibility = asof.alarms_filter(as_of_utc)
    sql = f"""
        SELECT {_ALARM_COLUMNS_SQL}
        FROM {backend.table("fact_alarms")}
        WHERE {scope_clause}
          AND {visibility.where_sql}
          AND (cleared_time_utc IS NULL OR cleared_time_utc > :as_of_utc)
        ORDER BY perceived_severity, event_time_utc
    """
    params = {**scope_params, **visibility.params}

    try:
        df = backend.query(sql, params)
    except DataUnavailableError as exc:
        return empty_result_with_warning(str(exc))

    df = asof.mask_alarm_cleared_time(df, as_of_utc)

    if df.empty:
        return empty_result_with_warning(f"no active alarms visible for {scope_desc} at {as_of}")

    severity_counts = df["perceived_severity"].value_counts().to_dict()
    summary = f"{scope_desc}: {len(df)} active alarm(s) ({severity_counts})"
    evidence = make_evidence(
        evidence_id=f"get_active_alarms:{scope_desc}:{as_of.isoformat()}",
        tool_name="get_active_alarms",
        title=f"Active alarms on {scope_desc}",
        summary=summary,
        df=df,
        source_tables=["fact_alarms"],
        as_of=as_of,
    )
    logger.info(
        "get_active_alarms complete",
        extra={
            "scope": scope_desc,
            "as_of": as_of,
            "row_count": len(df),
            "duration_ms": round((time.monotonic() - start) * 1000, 1),
        },
    )
    return ToolResult(evidence=[evidence])


class GetCoreAlarmsArgs(BaseModel):
    """Input schema for `get_core_alarms`."""

    as_of: datetime


def get_core_alarms(as_of: datetime, backend: DataBackend | None = None) -> ToolResult:
    """Alarms currently active on core-domain network elements (`ne_type='CORE'`).

    Core alarms (e.g. an AMF pool processing overload) have `site_id`/
    `ring_id` both `NULL` -- they aren't scoped to any one site or ring, so
    this never takes a `site_ids`/`ring_id` filter, unlike `get_active_alarms`.
    Use to find a market-wide root cause once `detect.py`'s `group_incidents`
    has flagged a market-wide candidate incident (anomalies spanning many
    rings at once).

    Args:
        as_of: Replay clock, as a naive local datetime.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        A `ToolResult` with one `Evidence` of currently-active CORE alarms.
    """
    backend = backend or get_backend()
    as_of_utc = asof.as_of_to_utc(as_of)
    visibility = asof.alarms_filter(as_of_utc)

    sql = f"""
        SELECT {_ALARM_COLUMNS_SQL}
        FROM {backend.table("fact_alarms")}
        WHERE ne_type = 'CORE'
          AND {visibility.where_sql}
          AND (cleared_time_utc IS NULL OR cleared_time_utc > :as_of_utc)
        ORDER BY perceived_severity, event_time_utc
    """
    try:
        df = backend.query(sql, visibility.params)
    except DataUnavailableError as exc:
        return empty_result_with_warning(str(exc))

    df = asof.mask_alarm_cleared_time(df, as_of_utc)

    if df.empty:
        return empty_result_with_warning(f"no active CORE alarms visible at {as_of}")

    severity_counts = df["perceived_severity"].value_counts().to_dict()
    summary = f"core: {len(df)} active alarm(s) ({severity_counts})"
    evidence = make_evidence(
        evidence_id=f"get_core_alarms:{as_of.isoformat()}",
        tool_name="get_core_alarms",
        title="Active core-domain alarms",
        summary=summary,
        df=df,
        source_tables=["fact_alarms"],
        as_of=as_of,
    )
    logger.info(
        "get_core_alarms complete", extra={"as_of": as_of, "row_count": len(df)}
    )
    return ToolResult(evidence=[evidence])


class AlarmStormSummaryArgs(BaseModel):
    """Input schema for `alarm_storm_summary`."""

    as_of: datetime
    window: TimeWindow | None = None
    site_ids: list[str] | None = None
    ring_id: str | None = None


def alarm_storm_summary(
    as_of: datetime,
    window: TimeWindow | None = None,
    site_ids: Sequence[str] | None = None,
    ring_id: str | None = None,
    backend: DataBackend | None = None,
) -> ToolResult:
    """Alarm counts grouped by type/severity/maintenance-flag over a window.

    Distinguishes noise from a real fault: a maintenance-flagged burst or a
    long tail of distinct `specific_problem` values (symptom alarms) reads
    differently from a handful of high-severity, non-maintenance alarms on a
    single root cause.

    Args:
        as_of: Replay clock; no data after this instant is read.
        window: Time range to cover; defaults to the 4 hours before `as_of`.
        site_ids: Restrict to these sites, if given.
        ring_id: Restrict to this ring, if given.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        A `ToolResult` with one `Evidence`, one row per
        (specific_problem, perceived_severity, maintenance_flag) group.
    """
    backend = backend or get_backend()
    window = window or asof.default_window(as_of, DEFAULT_EVIDENCE_WINDOW_HOURS)
    as_of_utc = asof.as_of_to_utc(as_of)
    window_utc = TimeWindow(
        start=asof.as_of_to_utc(window.start), end=asof.as_of_to_utc(window.end)
    )

    scope_clause = "1=1"
    scope_params: dict[str, object] = {}
    scope_desc = "all sites"
    if site_ids:
        scope_clause, scope_params = dialect.in_clause("site_id", site_ids, "site")
        scope_desc = f"sites {', '.join(site_ids)}"
    elif ring_id:
        scope_clause, scope_params = "ring_id = :ring_id", {"ring_id": ring_id}
        scope_desc = f"ring {ring_id}"

    visibility = asof.alarms_filter(as_of_utc)
    sql = f"""
        SELECT specific_problem, perceived_severity, maintenance_flag, COUNT(*) AS alarm_count
        FROM {backend.table("fact_alarms")}
        WHERE {scope_clause}
          AND event_time_utc BETWEEN :t0_utc AND :t1_utc
          AND {visibility.where_sql}
        GROUP BY specific_problem, perceived_severity, maintenance_flag
        ORDER BY alarm_count DESC
    """
    params = {
        **scope_params,
        "t0_utc": window_utc.start,
        "t1_utc": window_utc.end,
        **visibility.params,
    }

    try:
        df = backend.query(sql, params)
    except DataUnavailableError as exc:
        return empty_result_with_warning(str(exc))

    if df.empty:
        return empty_result_with_warning(
            f"no alarms visible for {scope_desc} in {window.start}-{window.end}"
        )

    total = int(df["alarm_count"].sum())
    top = df.iloc[0]
    summary = (
        f"{scope_desc}: {total} alarm(s) over {window.start:%H:%M}-{window.end:%H:%M}, "
        f"top: {top['specific_problem']} x{top['alarm_count']} ({top['perceived_severity']})"
    )
    evidence = make_evidence(
        evidence_id=f"alarm_storm_summary:{scope_desc}:{as_of.isoformat()}",
        tool_name="alarm_storm_summary",
        title=f"Alarm storm summary for {scope_desc}",
        summary=summary,
        df=df,
        source_tables=["fact_alarms"],
        as_of=as_of,
        time_window=window,
    )
    return ToolResult(evidence=[evidence])
