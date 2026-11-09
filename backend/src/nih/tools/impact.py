"""Customer-impact evidence tools: tickets, care contacts, field dispatches.

Where this sits in the flow:
    nih_gold.{fact_tickets,fact_care_contacts,fact_dispatches} ->
    [this module] -> every domain agent (M5) building an impact narrative,
    and the knowledge_agent cross-referencing ticket text.

What it does:
    Provides read-only, as_of-safe functions for open/visible tickets (with
    future resolution masked and work notes trimmed), care-contact volume,
    field dispatch status, and `list_incident_history` -- ticket history over
    an arbitrary window, grouped by parent/duplicate into incidents (unlike
    every other M3-A tool here, which only ever looks at one instant).

Key domain notes:
    - `get_tickets` is the tool the hero "no KI-7712 leak before 00:40 on 31
      Oct" check runs against: `nih.tools.asof.trim_work_notes` reconstructs
      each work-note line's real calendar day (bare "HH:MM" lines inherit
      the previous line's day; a "Mon DD HH:MM" line both dates itself and
      updates the day for every line after it), so a note written after
      midnight the next day is correctly excluded even though its bare time
      looks early.
    - `category_reported`/`parent_ticket_id` are kept exactly as typed by
      the reporting engineer (often wrong/missing, by design) -- never
      reinterpreted as ground truth here or by any caller. `list_incident_history`
      is the one function that *does* interpret `parent_ticket_id`, purely to
      cluster tickets for display -- it still never overrides a wrong
      `category_reported`.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from datetime import datetime
from typing import cast

import pandas as pd
from pydantic import BaseModel

from nih.config.constants import (
    DEFAULT_EVIDENCE_WINDOW_HOURS,
    TICKET_PRIORITY_RANK,
    TICKET_PRIORITY_SEVERITY,
)
from nih.data import dialect
from nih.data.base import DataBackend
from nih.data.errors import DataUnavailableError
from nih.data.factory import get_backend
from nih.tools import asof
from nih.tools.evidence import TimeWindow, ToolResult, empty_result_with_warning, make_evidence

logger = logging.getLogger(__name__)

_TICKET_COLUMNS_SQL = """
    ticket_id, created_ts_local, source, priority, status, title, description,
    category_reported, work_notes, site_id, ne_id, assigned_group, created_by,
    parent_ticket_id, related_change_id, resolution_code, resolved_ts_local,
    closed_ts_local, ring_id
"""


def _trim_work_notes_column(df: pd.DataFrame, as_of_local: datetime) -> pd.DataFrame:
    """Apply `asof.trim_work_notes` row-wise, using each row's own creation/closure."""
    if df.empty or "work_notes" not in df.columns:
        return df

    out = df.copy()
    trimmed = []
    for _, row in out.iterrows():
        work_notes = cast("str | None", row["work_notes"])
        created_ts_local = cast(datetime, row["created_ts_local"])
        closed_ts_local = cast("datetime | None", row["closed_ts_local"])
        closed_before = asof.is_ticket_closed_before(closed_ts_local, as_of_local)
        trimmed.append(
            asof.trim_work_notes(work_notes, created_ts_local, as_of_local, closed_before)
        )
    out["work_notes"] = trimmed
    return out


class GetTicketsArgs(BaseModel):
    """Input schema for `get_tickets`. Exactly one of `site_ids`/`ring_id` is set."""

    site_ids: list[str] | None = None
    ring_id: str | None = None
    as_of: datetime
    window: TimeWindow | None = None


def get_tickets(
    as_of: datetime,
    site_ids: Sequence[str] | None = None,
    ring_id: str | None = None,
    window: TimeWindow | None = None,
    backend: DataBackend | None = None,
) -> ToolResult:
    """Tickets visible at `as_of`, with future resolution masked and notes trimmed.

    Step 1: fetch tickets created at/before `as_of` on the requested scope.
    Step 2: trim each ticket's `work_notes` to lines whose reconstructed
        calendar timestamp is at/before `as_of` (full text kept only if the
        ticket closed before `as_of`) -- uses the *unmasked* `closed_ts_local`
        so the trim decision isn't affected by the masking in step 3.
    Step 3: mask `status`/`resolution_code`/`resolved_ts_*`/`closed_ts_*`/
        `parent_ticket_id` to "Open"/null wherever resolution happens after
        `as_of`.

    Args:
        as_of: Replay clock; no data after this instant is read.
        site_ids: Restrict to tickets on these sites. Mutually exclusive
            with `ring_id`.
        ring_id: Restrict to tickets on this ring. Mutually exclusive with
            `site_ids`.
        window: Restrict to tickets created in this window; defaults to no
            restriction beyond `as_of` visibility.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        A `ToolResult` with one `Evidence` of matching, as_of-safe tickets.

    Raises:
        ValueError: If neither or both of `site_ids`/`ring_id` are given.
    """
    backend = backend or get_backend()

    if bool(site_ids) == bool(ring_id):
        raise ValueError("get_tickets requires exactly one of site_ids or ring_id")

    if site_ids:
        scope_clause, scope_params = dialect.in_clause("site_id", site_ids, "site")
        scope_desc = f"sites {', '.join(site_ids)}"
    else:
        scope_clause, scope_params = "ring_id = :ring_id", {"ring_id": ring_id}
        scope_desc = f"ring {ring_id}"

    visibility = asof.tickets_filter(as_of)
    window_clause = ""
    params = {**scope_params, **visibility.params}
    if window is not None:
        window_clause = "AND created_ts_local BETWEEN :t0 AND :t1"
        params.update({"t0": window.start, "t1": window.end})

    sql = f"""
        SELECT {_TICKET_COLUMNS_SQL}
        FROM {backend.table("fact_tickets")}
        WHERE {scope_clause}
          AND {visibility.where_sql}
          {window_clause}
        ORDER BY created_ts_local
    """

    try:
        df = backend.query(sql, params)
    except DataUnavailableError as exc:
        return empty_result_with_warning(str(exc))

    if df.empty:
        return empty_result_with_warning(f"no tickets visible for {scope_desc} at {as_of}")

    df = _trim_work_notes_column(df, as_of)
    df = asof.mask_ticket_future_fields(df, as_of)

    summary = f"{scope_desc}: {len(df)} ticket(s) visible at {as_of}"
    evidence = make_evidence(
        evidence_id=f"get_tickets:{scope_desc}:{as_of.isoformat()}",
        tool_name="get_tickets",
        title=f"Tickets for {scope_desc}",
        summary=summary,
        df=df,
        source_tables=["fact_tickets"],
        as_of=as_of,
        time_window=window,
        query_id="Q12",
    )
    return ToolResult(evidence=[evidence])


class GetCareContactsArgs(BaseModel):
    """Input schema for `get_care_contacts`. Exactly one of `site_ids`/`ring_id` is set."""

    site_ids: list[str] | None = None
    ring_id: str | None = None
    as_of: datetime
    window: TimeWindow | None = None


def get_care_contacts(
    as_of: datetime,
    site_ids: Sequence[str] | None = None,
    ring_id: str | None = None,
    window: TimeWindow | None = None,
    backend: DataBackend | None = None,
) -> ToolResult:
    """Customer-care contact counts, by category, over a window.

    Args:
        as_of: Replay clock; no data after this instant is read.
        site_ids: Restrict to these serving sites. Mutually exclusive with
            `ring_id`.
        ring_id: Restrict to this ring. Mutually exclusive with `site_ids`.
        window: Time range to cover; defaults to the 2 hours before `as_of`.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        A `ToolResult` with one `Evidence`, one row per (site, category).

    Raises:
        ValueError: If both `site_ids` and `ring_id` are given.
    """
    backend = backend or get_backend()
    window = window or asof.default_window(as_of, DEFAULT_EVIDENCE_WINDOW_HOURS)

    if site_ids and ring_id:
        raise ValueError("get_care_contacts accepts at most one of site_ids or ring_id")

    scope_clause = "1=1"
    scope_params: dict[str, object] = {}
    scope_desc = "all sites"
    if site_ids:
        scope_clause, scope_params = dialect.in_clause("serving_site_id", site_ids, "site")
        scope_desc = f"sites {', '.join(site_ids)}"
    elif ring_id:
        scope_clause, scope_params = "ring_id = :ring_id", {"ring_id": ring_id}
        scope_desc = f"ring {ring_id}"

    visibility = asof.event_time_filter("contact_ts_local", as_of)
    sql = f"""
        SELECT serving_site_id, category, COUNT(*) AS contact_count
        FROM {backend.table("fact_care_contacts")}
        WHERE {scope_clause}
          AND contact_ts_local BETWEEN :t0 AND :t1
          AND {visibility.where_sql}
        GROUP BY serving_site_id, category
        ORDER BY contact_count DESC
    """
    params = {**scope_params, "t0": window.start, "t1": window.end, **visibility.params}

    try:
        df = backend.query(sql, params)
    except DataUnavailableError as exc:
        return empty_result_with_warning(str(exc))

    if df.empty:
        return empty_result_with_warning(f"no care contacts visible for {scope_desc} at {as_of}")

    total = int(df["contact_count"].sum())
    summary = f"{scope_desc}: {total} care contact(s) over {window.start:%H:%M}-{window.end:%H:%M}"
    evidence = make_evidence(
        evidence_id=f"get_care_contacts:{scope_desc}:{as_of.isoformat()}",
        tool_name="get_care_contacts",
        title=f"Care contacts for {scope_desc}",
        summary=summary,
        df=df,
        source_tables=["fact_care_contacts"],
        as_of=as_of,
        time_window=window,
        query_id="Q11",
    )
    return ToolResult(evidence=[evidence])


class GetDispatchesArgs(BaseModel):
    """Input schema for `get_dispatches`."""

    site_id: str | None = None
    ticket_id: str | None = None
    as_of: datetime


def get_dispatches(
    as_of: datetime,
    site_id: str | None = None,
    ticket_id: str | None = None,
    backend: DataBackend | None = None,
) -> ToolResult:
    """Field dispatches visible at `as_of`, with future arrival/completion masked.

    Args:
        as_of: Replay clock; no data after this instant is read.
        site_id: Restrict to this site, if given.
        ticket_id: Restrict to this ticket's dispatch(es), if given.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        A `ToolResult` with one `Evidence` of matching dispatches.

    Raises:
        ValueError: If neither `site_id` nor `ticket_id` is given.
    """
    backend = backend or get_backend()

    if not site_id and not ticket_id:
        raise ValueError("get_dispatches requires at least one of site_id or ticket_id")

    scope_clauses = []
    params: dict[str, object] = {}
    if site_id:
        scope_clauses.append("site_id = :site_id")
        params["site_id"] = site_id
    if ticket_id:
        scope_clauses.append("ticket_id = :ticket_id")
        params["ticket_id"] = ticket_id
    scope_clause = " AND ".join(scope_clauses)
    scope_desc = site_id or ticket_id

    visibility = asof.event_time_filter("dispatched_ts_local", as_of)
    sql = f"""
        SELECT dispatch_id, ticket_id, site_id, work_type, action_taken, parts_replaced,
               outcome, tech_notes, dispatched_ts_local, arrived_ts_local, completed_ts_local
        FROM {backend.table("fact_dispatches")}
        WHERE {scope_clause}
          AND {visibility.where_sql}
        ORDER BY dispatched_ts_local
    """
    params.update(visibility.params)

    try:
        df = backend.query(sql, params)
    except DataUnavailableError as exc:
        return empty_result_with_warning(str(exc))

    df = asof.mask_dispatch_future_fields(df, as_of)

    if df.empty:
        return empty_result_with_warning(f"no dispatches visible for {scope_desc} at {as_of}")

    summary = f"{scope_desc}: {len(df)} dispatch(es) visible at {as_of}"
    evidence = make_evidence(
        evidence_id=f"get_dispatches:{scope_desc}:{as_of.isoformat()}",
        tool_name="get_dispatches",
        title=f"Dispatches for {scope_desc}",
        summary=summary,
        df=df,
        source_tables=["fact_dispatches"],
        as_of=as_of,
        query_id="Q14",
    )
    return ToolResult(evidence=[evidence])


class ListIncidentHistoryArgs(BaseModel):
    """Input schema for `list_incident_history`."""

    start: datetime
    end: datetime
    as_of: datetime


def _group_tickets_into_incidents(df: pd.DataFrame) -> pd.DataFrame:
    """Group as_of-masked ticket rows by parent/duplicate into one row per incident.

    A ticket with no `parent_ticket_id` is its own incident root; a ticket
    that names one is a duplicate folded into that root's group (the dataset
    only ever links one level deep -- a root never itself has a parent).

    Args:
        df: Ticket rows, already `asof.mask_ticket_future_fields`-masked,
            with at least `ticket_id`, `parent_ticket_id`, `created_ts_local`,
            `title`, `priority`, `site_id`, `status`.

    Returns:
        One row per incident, newest `first_seen` first: `incident_id` (the
        root ticket id), `first_seen`, `title` and `status` (the root
        ticket's own, as the earliest-created row in the group), `severity`
        (the worst/lowest-P priority seen anywhere in the group),
        `ticket_count`, and `site_ids` (sorted, deduped, nulls dropped).
    """
    out = df.sort_values("created_ts_local").copy()
    has_parent = out["parent_ticket_id"].notna()
    out["root_id"] = out["parent_ticket_id"].where(has_parent, out["ticket_id"])

    incidents: list[dict[str, object]] = []
    for root_id, group in out.groupby("root_id", sort=False):
        root_row = group.iloc[0]  # earliest-created ticket in the group
        priorities = [p for p in group["priority"] if pd.notna(p)]
        worst_priority = (
            min(priorities, key=lambda p: TICKET_PRIORITY_RANK.get(p, 99)) if priorities else None
        )
        site_ids = sorted({s for s in group["site_id"] if pd.notna(s)})
        incidents.append(
            {
                "incident_id": root_id,
                "first_seen": group["created_ts_local"].min(),
                "title": root_row["title"],
                "severity": (
                    TICKET_PRIORITY_SEVERITY.get(worst_priority, "unknown")
                    if worst_priority is not None
                    else "unknown"
                ),
                "ticket_count": len(group),
                "site_ids": site_ids,
                "status": root_row["status"],
            }
        )
    return (
        pd.DataFrame(incidents)
        .sort_values("first_seen", ascending=False)
        .reset_index(drop=True)
    )


def list_incident_history(
    start: datetime,
    end: datetime,
    as_of: datetime,
    backend: DataBackend | None = None,
) -> ToolResult:
    """NOC trouble tickets created in a window, grouped by parent/duplicate into incidents.

    Unlike `detect_anomalies` (which only ever looks at one instant, `as_of`),
    this answers "what incidents happened in this window" questions.

    Step 1: fetch every ticket created in `[start, min(end, as_of)]` --
        `end` is silently clipped to the replay clock, never queried beyond it.
    Step 2: mask future resolution/closure (`asof.mask_ticket_future_fields`,
        same as `get_tickets`) so a ticket's status reflects only what was
        knowable by `as_of`. `parent_ticket_id` is itself one of the masked
        fields -- a duplicate is only as_of-safely "known" to be a duplicate
        once that ticket resolves, so a not-yet-resolved duplicate reports
        as its own separate incident until then, same as a NOC engineer
        would see it.
    Step 3: group into incidents (`_group_tickets_into_incidents`).

    Args:
        start: Window start (inclusive), local time.
        end: Window end (inclusive), local time -- clipped to `as_of`.
        as_of: Replay clock; no ticket created after this instant is read,
            and no field is unmasked beyond it.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        A `ToolResult` with one `Evidence`, one row per incident, newest
        `first_seen` first.
    """
    backend = backend or get_backend()
    effective_end = min(end, as_of)

    sql = f"""
        SELECT {_TICKET_COLUMNS_SQL}
        FROM {backend.table("fact_tickets")}
        WHERE created_ts_local BETWEEN :start AND :end
        ORDER BY created_ts_local
    """
    try:
        df = backend.query(sql, {"start": start, "end": effective_end})
    except DataUnavailableError as exc:
        return empty_result_with_warning(str(exc))

    if df.empty:
        return empty_result_with_warning(
            f"no tickets visible between {start} and {effective_end}"
        )

    df = asof.mask_ticket_future_fields(df, as_of)
    incidents = _group_tickets_into_incidents(df)

    summary = (
        f"{len(incidents)} incident(s) from {len(df)} ticket(s) visible "
        f"{start:%b %d %H:%M} - {effective_end:%b %d %H:%M}"
    )
    evidence = make_evidence(
        evidence_id=f"list_incident_history:{start.isoformat()}:{effective_end.isoformat()}",
        tool_name="list_incident_history",
        title=f"Incident history, {start:%b %d} - {effective_end:%b %d}",
        summary=summary,
        df=incidents,
        source_tables=["fact_tickets"],
        as_of=as_of,
        time_window=TimeWindow(start=start, end=effective_end),
    )
    return ToolResult(evidence=[evidence])
