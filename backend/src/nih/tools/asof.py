"""The single `as_of`/leakage-safety module every domain tool depends on.

Where this sits in the flow:
    nih.tools.{network,transport,alarms,changes,topology,context,impact} ->
    [this module] -> nih.data.* (SQL `WHERE` fragments) and back ->
    [this module] (post-fetch pandas masking) -> nih.tools.evidence.

What it does:
    Centralises every "what was visible at as_of" rule from
    docs/05_data_plan.md and the M3-A task brief in one place, in two layers:

    1. Row-visibility SQL-fragment builders (`*_filter` functions) -- each
       returns a `WHERE`-clause fragment plus its own bind-parameter dict, so
       a domain tool just splices the fragment into its SQL's `WHERE` clause.
    2. Post-fetch pandas masking (`mask_*`/`trim_*` functions) -- applied
       after the SQL round-trip, for rules that are per-row conditional
       (ticket status, change status) or involve string parsing (work notes)
       not well suited to portable SQL.
    3. In-memory knowledge-vault visibility (`kb_doc_visible`, M4) -- no SQL
       table is involved (nih.rag.retriever reads a local parquet file
       directly), so this is a plain Python predicate rather than a `*_filter`.

    No domain tool module re-implements a visibility rule locally; a future
    correction to any rule touches only this file.

Key domain notes:
    - All timestamps are naive local wall-clock datetimes (matching the
      ETL's own convention in databricks/notebooks/_transforms.py), except
      `fm_alarms`, which is UTC-native -- `as_of_to_utc` converts once, at
      the alarms/power-status call sites.
    - `pm_transport_5min`/`fact_transport_5m` has no arrival-time column at
      all (confirmed against the bronze CSV header -- see
      docs/05_data_plan.md); `transport_pm_filter` is intentionally simpler
      than `cell_pm_filter` for this reason, not an oversight.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

import pandas as pd

from nih.config.constants import MARKET_UTC_OFFSET_HOURS
from nih.tools.evidence import TimeWindow

# event_time_filter is only ever called with one of these two columns --
# both are internal, fixed strings, never user input, but the allowlist is
# kept anyway as defense-in-depth since this is the one function in the
# module that f-string-interpolates a caller-supplied string into SQL.
_ALLOWED_EVENT_TIME_COLUMNS = {"dispatched_ts_local", "contact_ts_local"}


@dataclass(frozen=True)
class AsOfFilter:
    """A `WHERE`-clause fragment plus the bind parameters it references."""

    where_sql: str
    params: dict[str, Any] = field(default_factory=dict)


def as_of_to_utc(as_of_local: datetime) -> datetime:
    """Convert a naive local `as_of` to the naive UTC equivalent.

    `fm_alarms` is the only UTC-native table (local = utc - 4h); every other
    table stays in local time throughout `nih.tools`.

    Args:
        as_of_local: The replay clock, as a naive local datetime.

    Returns:
        The same instant as a naive UTC datetime.
    """
    return as_of_local - timedelta(hours=MARKET_UTC_OFFSET_HOURS)


def default_window(as_of_local: datetime, hours: float) -> TimeWindow:
    """Build a `[as_of - hours, as_of]` window for tools called with no explicit one.

    Args:
        as_of_local: The replay clock.
        hours: Lookback length, in hours.

    Returns:
        A `TimeWindow` ending exactly at `as_of_local`.
    """
    return TimeWindow(start=as_of_local - timedelta(hours=hours), end=as_of_local)


# --- Layer 1: row-visibility SQL fragments -----------------------------------


def cell_pm_filter(as_of_local: datetime, table_alias: str = "") -> AsOfFilter:
    """Cell PM is hidden until both its interval time and its file have arrived.

    Args:
        as_of_local: The replay clock.
        table_alias: Optional SQL table alias prefix (including the trailing
            '.', e.g. "p."), for a query that joins `pm_cell_15min` to
            another table (or to itself, as a CTE) under an alias -- see
            `nih.tools.query_library`'s Q16 (sleeping cells), which applies
            this filter twice under two different aliases.
    """
    return AsOfFilter(
        where_sql=(
            f"{table_alias}ts_local <= :as_of AND {table_alias}file_received_ts_local <= :as_of"
        ),
        params={"as_of": as_of_local},
    )


def transport_pm_filter(as_of_local: datetime, table_alias: str = "") -> AsOfFilter:
    """Transport PM has no arrival-delay column -- visible on `ts_local` alone.

    Args:
        as_of_local: The replay clock.
        table_alias: Optional SQL table alias prefix (including the trailing
            '.'), for a query that joins `fact_transport_5m`/`pm_transport_5min`
            to another table under an alias.
    """
    return AsOfFilter(where_sql=f"{table_alias}ts_local <= :as_of", params={"as_of": as_of_local})


def alarms_filter(as_of_utc: datetime) -> AsOfFilter:
    """An alarm is visible once the NOC would have received it."""
    return AsOfFilter(where_sql="received_time_utc <= :as_of_utc", params={"as_of_utc": as_of_utc})


def tickets_filter(as_of_local: datetime) -> AsOfFilter:
    """A ticket is visible once it was created."""
    return AsOfFilter(where_sql="created_ts_local <= :as_of", params={"as_of": as_of_local})


def changes_filter(as_of_local: datetime) -> AsOfFilter:
    """A change is visible once it started, or once it was merely planned.

    Reproduces the primary scenario exclusion exactly: a change whose `planned_start` is
    still in the future (e.g. CHG-1030-E01 at 21:20, relative to a 19:15
    as_of) is excluded entirely, not shown as "planned".
    """
    return AsOfFilter(
        where_sql=(
            "(actual_start_local <= :as_of) "
            "OR (actual_start_local IS NULL AND planned_start_local <= :as_of)"
        ),
        params={"as_of": as_of_local},
    )


def sw_history_filter(as_of_local: datetime, table_alias: str = "") -> AsOfFilter:
    """A software-build period is visible iff it was active at `as_of`.

    Flips correctly in both directions: a build that started before `as_of`
    and hasn't ended yet (rollout), and one whose predecessor ended before
    `as_of` after a later rollback.

    Args:
        as_of_local: The replay clock.
        table_alias: Optional SQL table alias prefix (including the trailing
            '.', e.g. "h."), for use in a query that joins
            `inventory_sw_history` to another table under an alias.
    """
    return AsOfFilter(
        where_sql=(
            f"{table_alias}effective_from_local <= :as_of "
            f"AND ({table_alias}effective_to_local IS NULL "
            f"OR {table_alias}effective_to_local > :as_of)"
        ),
        params={"as_of": as_of_local},
    )


def weather_observed_filter(as_of_local: datetime) -> AsOfFilter:
    """Observed weather is visible once it happened; the events calendar has no such gate."""
    return AsOfFilter(where_sql="ts_local <= :as_of", params={"as_of": as_of_local})


def event_time_filter(column: str, as_of_local: datetime) -> AsOfFilter:
    """A generic "visible once this event-time column has passed" filter.

    Used by `get_dispatches` (`dispatched_ts_local`) and `get_care_contacts`
    (`contact_ts_local`) -- tables with a single event timestamp and no
    further maskable sub-fields relative to it.

    Args:
        column: Must be one of `_ALLOWED_EVENT_TIME_COLUMNS`.
        as_of_local: The replay clock.

    Raises:
        ValueError: If `column` isn't an allowlisted column name.
    """
    if column not in _ALLOWED_EVENT_TIME_COLUMNS:
        raise ValueError(f"event_time_filter: column {column!r} is not allowlisted")
    return AsOfFilter(where_sql=f"{column} <= :as_of", params={"as_of": as_of_local})


# --- Layer 2: post-fetch pandas masking --------------------------------------


def mask_alarm_cleared_time(df: pd.DataFrame, as_of_utc: datetime) -> pd.DataFrame:
    """Hide `cleared_time_*` for alarms that clear after `as_of` (still "active").

    Args:
        df: Rows already filtered by `alarms_filter` (so every row's
            `received_time_utc <= as_of_utc`).
        as_of_utc: The replay clock, in UTC.

    Returns:
        A copy of `df` with `cleared_time_utc`/`cleared_time_local` set to
        null wherever `cleared_time_utc > as_of_utc`.
    """
    out = df.copy()
    if "cleared_time_utc" not in out.columns:
        return out

    leaks_future_clear = out["cleared_time_utc"].notna() & (out["cleared_time_utc"] > as_of_utc)
    out.loc[leaks_future_clear, "cleared_time_utc"] = pd.NaT
    if "cleared_time_local" in out.columns:
        out.loc[leaks_future_clear, "cleared_time_local"] = pd.NaT
    return out


_TICKET_MASKED_FIELDS = (
    "resolution_code",
    "resolved_ts_local",
    "resolved_ts_utc",
    "closed_ts_local",
    "closed_ts_utc",
    "parent_ticket_id",
)


def mask_ticket_future_fields(df: pd.DataFrame, as_of_local: datetime) -> pd.DataFrame:
    """Mask a ticket's resolution/closure to "Open" if it happens after `as_of`.

    Args:
        df: Rows already filtered by `tickets_filter`.
        as_of_local: The replay clock.

    Returns:
        A copy of `df` where any row resolved or closed after `as_of` has
        `status` forced to "Open" and every field in `_TICKET_MASKED_FIELDS`
        nulled out. A ticket already resolved/closed before `as_of` is
        returned with its real status and fields intact.
    """
    out = df.copy()
    resolved_future = pd.Series(False, index=out.index)
    if "resolved_ts_local" in out.columns:
        resolved_future = out["resolved_ts_local"].notna() & (
            out["resolved_ts_local"] > as_of_local
        )
    closed_future = pd.Series(False, index=out.index)
    if "closed_ts_local" in out.columns:
        closed_future = out["closed_ts_local"].notna() & (out["closed_ts_local"] > as_of_local)

    must_mask = resolved_future | closed_future
    if "status" in out.columns:
        out.loc[must_mask, "status"] = "Open"
    for column in _TICKET_MASKED_FIELDS:
        if column in out.columns:
            out.loc[must_mask, column] = None
    return out


def is_ticket_closed_before(closed_ts_local: datetime | None, as_of_local: datetime) -> bool:
    """Return whether a ticket's `closed_ts_local` is on/before `as_of`.

    Used by callers to decide whether `trim_work_notes` should keep a
    ticket's notes in full (closed before as_of) or trim them (still open,
    or closed in the future relative to as_of).

    Args:
        closed_ts_local: The ticket's closure time, `None`, or (when read
            from a DataFrame) a `pandas.NaT` for a missing value -- both
            treated as "not closed".
        as_of_local: The replay clock.
    """
    if pd.isna(closed_ts_local):
        return False
    return closed_ts_local <= as_of_local


# A bare line is "HH:MM <text>", implicitly on the "current" day (see below).
_BARE_TIME_RE = re.compile(r"^(\d{2}):(\d{2})\s")
# A day-rollover line spells the date out, e.g. "Oct 31 00:40 vendor TAC ...",
# confirmed directly against qih_telecom_synthetic_v1/bronze/tt_tickets.csv
# (TT-2600063's work_notes): the generator only adds this "Mon DD" prefix on
# the line where the day actually changes: every later line stays dated too.
_DATED_TIME_RE = re.compile(r"^([A-Za-z]{3})\s+(\d{1,2})\s+(\d{2}):(\d{2})\s")


def trim_work_notes(
    work_notes: str | None,
    ticket_created_local: datetime,
    as_of_local: datetime,
    closed_before_as_of: bool,
) -> str | None:
    """Trim a ticket's free-text work notes to lines visible at `as_of`.

    Work notes are terse, mostly-same-day lines, e.g. "13:45 dispatched
    tech"; a line's leading "HH:MM" is implicitly on the same calendar day as
    the line before it, starting from `ticket_created_local`'s day -- unless
    the line spells the date out ("Oct 31 00:40 ..."), which both reproduces
    that line's real date and updates the implicit day for every line after
    it. An untimestamped line is dropped. If the ticket was already closed
    before `as_of`, the notes are known-final and returned whole.

    Args:
        work_notes: The raw multi-line notes field, or `None`.
        ticket_created_local: The ticket's `created_ts_local`, anchoring the
            implicit day for its first (bare-time) notes.
        as_of_local: The replay clock.
        closed_before_as_of: `True` iff the ticket's `closed_ts_local` is on
            or before `as_of_local` (see `is_ticket_closed_before`).

    Returns:
        The trimmed notes (or the original text, unchanged, when
        `closed_before_as_of`), or `None`/empty input unchanged.
    """
    if pd.isna(work_notes) or not work_notes or closed_before_as_of:
        return work_notes

    current_date = ticket_created_local.date()
    kept_lines: list[str] = []

    for line in work_notes.split("\n"):
        dated_match = _DATED_TIME_RE.match(line)
        bare_match = _BARE_TIME_RE.match(line)

        if dated_match:
            month_abbr, day_str, hour_str, minute_str = dated_match.groups()
            try:
                current_date = datetime.strptime(
                    f"{ticket_created_local.year} {month_abbr} {day_str}", "%Y %b %d"
                ).date()
            except ValueError:
                continue  # unparseable month/day -- treat as untimestamped
        elif bare_match:
            hour_str, minute_str = bare_match.groups()
        else:
            continue  # untimestamped line, dropped

        line_dt = datetime(
            current_date.year, current_date.month, current_date.day, int(hour_str), int(minute_str)
        )
        if line_dt <= as_of_local:
            kept_lines.append(line)

    return "\n".join(kept_lines)


def mask_change_future_fields(df: pd.DataFrame, as_of_local: datetime) -> pd.DataFrame:
    """Mask a change's actual-completion fields if they land after `as_of`.

    Args:
        df: Rows already filtered by `changes_filter`.
        as_of_local: The replay clock.

    Returns:
        A copy of `df`. Rows with no `actual_start_local` yet (visible only
        as "planned") get `status` forced to "Planned" and
        `actual_end_local`/`actual_end_utc` nulled. Started rows whose
        `actual_end_local` is after `as_of` get `status` forced to
        "In Progress" and `actual_end_local`/`actual_end_utc` nulled.
    """
    out = df.copy()
    if "actual_start_local" not in out.columns:
        return out

    not_started = out["actual_start_local"].isna()
    if "status" in out.columns:
        out.loc[not_started, "status"] = "Planned"
    for column in ("actual_end_local", "actual_end_utc"):
        if column in out.columns:
            out.loc[not_started, column] = None

    ends_in_future = pd.Series(False, index=out.index)
    if "actual_end_local" in out.columns:
        ends_in_future = (
            (~not_started)
            & out["actual_end_local"].notna()
            & (out["actual_end_local"] > as_of_local)
        )
    if "status" in out.columns:
        out.loc[ends_in_future, "status"] = "In Progress"
    for column in ("actual_end_local", "actual_end_utc"):
        if column in out.columns:
            out.loc[ends_in_future, column] = None
    return out


_DISPATCH_COMPLETION_FIELDS = (
    "completed_ts_local",
    "completed_ts_utc",
    "outcome",
    "parts_replaced",
    "tech_notes",
)


def mask_dispatch_future_fields(df: pd.DataFrame, as_of_local: datetime) -> pd.DataFrame:
    """Mask a dispatch's arrival/completion sub-fields if they land after `as_of`.

    Args:
        df: Rows already filtered by `event_time_filter("dispatched_ts_local", ...)`.
        as_of_local: The replay clock.

    Returns:
        A copy of `df` with `arrived_ts_local`/`_utc` nulled when the arrival
        is in the future, and every field in `_DISPATCH_COMPLETION_FIELDS`
        (the completion record -- outcome/parts/notes are only known once
        work is actually completed) nulled when `completed_ts_local` is in
        the future.
    """
    out = df.copy()

    if "arrived_ts_local" in out.columns:
        arrives_future = out["arrived_ts_local"].notna() & (out["arrived_ts_local"] > as_of_local)
        out.loc[arrives_future, "arrived_ts_local"] = None
        if "arrived_ts_utc" in out.columns:
            out.loc[arrives_future, "arrived_ts_utc"] = None

    if "completed_ts_local" in out.columns:
        completes_future = out["completed_ts_local"].notna() & (
            out["completed_ts_local"] > as_of_local
        )
        for column in _DISPATCH_COMPLETION_FIELDS:
            if column in out.columns:
                out.loc[completes_future, column] = None
    return out


# --- Layer 3: in-memory knowledge-vault visibility (no SQL table involved) --


def kb_doc_visible(doc_date: date, as_of_local: datetime) -> bool:
    """Whether a knowledge-vault document was published by `as_of`.

    `_doc_index.csv`'s `doc_date` carries no time-of-day, so this compares at
    date granularity: a document dated on or before `as_of`'s calendar date is
    visible, regardless of what time of day `as_of` is. This is the rule that
    makes KV-001 (`doc_date = 2026-10-19`) visible at the primary scenario `as_of`
    (30 Oct 19:15) but hidden at the time-safety test's `as_of` of any time on
    18 Oct, since `2026-10-19 > 2026-10-18` either way.

    Args:
        doc_date: The document's publication date.
        as_of_local: The replay clock.

    Returns:
        `True` iff `doc_date <= as_of_local.date()`.
    """
    return doc_date <= as_of_local.date()
