"""Deterministic timeline construction and tool-call conclusion lines.

Where this sits in the flow:
    `InvestigationState.evidence`/`findings`/`trace` -> [this module] ->
    `nih.agents.nodes.report_writer` (the report's `propagation_timeline`)
    and `nih.agents.tooling` (`TraceEvent.conclusion` at `tool_result`
    emission).

What it does:
    Builds the report's propagation timeline straight from evidence rows'
    real event-time columns -- never an LLM call, never the evidence_id's
    `as_of` stamp -- and the one-line "what this tool call showed"
    conclusion shown under each `tool_call`/`tool_result` pair in both the
    live trace and the report's Timeline tab.

Key domain notes:
    - Every table in this codebase except `fm_alarms` is local EDT; this
      module never converts time zones itself, it only reads whichever
      `*_local` column a tool's rows already carry.
    - A tool with no registered event-time column (e.g. `search_knowledge`,
      which cites a knowledge-vault passage, not a network event) never
      produces a `TimelineEntry` -- no claim to a timeline entry without a
      real timestamp backing it.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime
from typing import Any, cast

from nih.agents.state import Finding, TimelineEntry
from nih.tools.evidence import Evidence

# Per-tool-name event-time column(s), checked in priority order (first
# non-null column wins). `compare_rings` is handled separately below -- its
# evidence has no per-row timestamp, only a `time_window` over the
# comparison band.
_EVENT_TIME_COLUMNS: dict[str, tuple[str, ...]] = {
    "get_recent_changes": ("actual_start_local", "planned_start_local"),
    "get_sw_state": ("effective_from_local",),
    "get_sw_footprint": ("effective_from_local",),
    "get_active_alarms": ("event_time_local",),
    "get_core_alarms": ("event_time_local",),
    "get_csr_transport": ("ts_local",),
    "utilisation_history": ("ts_local",),
    "get_site_kpis": ("ts_local",),
    "get_cell_kpis": ("ts_local",),
}


def _row_event_time(row: dict[str, Any], columns: tuple[str, ...]) -> datetime | None:
    """The first non-null value among `columns` present on `row`, if any."""
    for col in columns:
        value = row.get(col)
        if value is not None:
            return cast(datetime, value)  # a pandas Timestamp/datetime already on the row
    return None


def _row_matching_text(rows: list[dict[str, Any]], text: str) -> dict[str, Any] | None:
    """The first row one of whose id-like fields appears verbatim in `text`, if any.

    An evidence item commonly carries several rows (e.g. every recent change
    on a ring); a citing claim usually names one specific row by its id
    (e.g. a change_id) -- matching on that is how the right row's event
    time, not just whichever row happens to be most recent, gets picked.
    Checks `*_id`-named fields first (the most specific/least ambiguous),
    then falls back to any other reasonably-long string field.
    """
    id_keys = [k for row in rows for k in row if k.endswith("_id")]
    other_keys = [k for row in rows for k in row if not k.endswith("_id")]
    for keys in (id_keys, other_keys):
        for row in rows:
            for key in keys:
                value = row.get(key)
                if isinstance(value, str) and len(value) >= 4 and value in text:
                    return row
    return None


def _extract_event_time(evidence: Evidence, claim: str | None = None) -> datetime | None:
    """The one real event time behind `evidence`, per `_EVENT_TIME_COLUMNS`.

    When an evidence item carries several rows with different event times
    (e.g. several changes on one ring), the row the citing `claim` actually
    names (by a matching id-like field) is preferred; only falls back to the
    most recent qualifying row across the whole item when no row matches
    (or no claim was given) -- without this, an evidence item spanning many
    changes could surface a different change's timestamp than the one the
    claim is actually about.

    Args:
        evidence: One evidence item to extract a timestamp from.
        claim: The citing `Finding.claim` text, if any.

    Returns:
        The extracted event time, or `None` if this tool isn't registered
        in `_EVENT_TIME_COLUMNS` (or has no qualifying column populated).
    """
    if evidence.tool_name == "compare_rings":
        # The comparison describes the state AT the end of its window (as_of); the
        # window start (hours earlier) put it at a misleading 15:15 (fixed 10 Nov).
        return evidence.time_window.end if evidence.time_window else None
    columns = _EVENT_TIME_COLUMNS.get(evidence.tool_name)
    if not columns:
        return None
    # Software footprint/state rows share one build string, so text-matching the
    # claim picks an arbitrary row (it surfaced a 30 Sep pilot as "14 CSRs on the
    # build"). The latest effective_from is when the stated footprint came to be.
    if claim and evidence.tool_name not in {"get_sw_footprint", "get_sw_state"}:
        matched_row = _row_matching_text(evidence.rows, claim)
        if matched_row is not None:
            matched_time = _row_event_time(matched_row, columns)
            if matched_time is not None:
                return matched_time
    times = [t for row in evidence.rows if (t := _row_event_time(row, columns)) is not None]
    return max(times) if times else None


def conclusion_from_evidence(evidence_items: Sequence[Evidence]) -> str | None:
    """A deterministic one-line "what this tool call showed", from `Evidence.summary` alone.

    Used both for the live trace (`tool_result` emission, before any
    specialist finding exists yet) and as the Timeline tab's fallback when
    no finding cites the evidence.

    Args:
        evidence_items: Every `Evidence` one tool call produced (e.g.
            `compare_rings` returns two, one per ring).

    Returns:
        The joined summaries, or `None` if `evidence_items` is empty.
    """
    if not evidence_items:
        return None
    return "; ".join(e.summary for e in evidence_items)


def _claim_for(evidence_id: str, findings: Sequence[Finding]) -> str | None:
    """The first specialist finding's claim that cites `evidence_id`, if any."""
    return next((f.claim for f in findings if evidence_id in f.evidence_ids), None)


def build_timeline(
    evidence: dict[str, Evidence],
    findings: Sequence[Finding],
    cited_evidence_ids: Iterable[str],
) -> list[TimelineEntry]:
    """Deterministically build the propagation timeline from real evidence-row event times.

    Replaces asking an LLM to invent timeline entries -- the old prompt had
    no real timestamp data in it and the model ended up copying the
    evidence_id's trailing `as_of` stamp instead. No LLM call here at all.

    Args:
        evidence: The run's evidence store.
        findings: Every specialist's cited findings -- a finding's own claim
            text is preferred over the raw `Evidence.summary`, when one
            cites the same evidence_id.
        cited_evidence_ids: The evidence ids worth showing on the timeline
            (typically the winning hypothesis's supporting/contradicting ids).

    Returns:
        One `TimelineEntry` per id (deduplicated) that resolves to a real
        event time, sorted chronologically. An id with no recognised
        event-time column is silently skipped -- no fabricated timestamp.
    """
    entries: list[TimelineEntry] = []
    seen: set[str] = set()
    for evidence_id in cited_evidence_ids:
        if evidence_id in seen:
            continue
        seen.add(evidence_id)
        item = evidence.get(evidence_id)
        if item is None:
            continue
        description = _claim_for(evidence_id, findings) or item.summary
        ts_local = _extract_event_time(item, claim=description)
        if ts_local is None:
            continue
        entries.append(
            TimelineEntry(ts_local=ts_local, description=description, evidence_ids=[evidence_id])
        )
    entries.sort(key=lambda e: e.ts_local)
    return entries


def validate_timeline_entries(
    entries: list[TimelineEntry], evidence: dict[str, Evidence]
) -> list[TimelineEntry]:
    """Drop any entry whose citations don't resolve, or whose time isn't in the evidence.

    A regression guard, not a runtime safety net: `build_timeline` is the
    only producer of `TimelineEntry` objects and only ever derives
    `ts_local` from a real evidence row (using the entry's own
    `description` as the claim text, same as `build_timeline` did), so a
    mismatch here would mean a caller built (or hand-edited) an entry some
    other way.

    Args:
        entries: Candidate timeline entries.
        evidence: The run's evidence store.

    Returns:
        The subset of `entries` that is internally consistent.
    """
    valid: list[TimelineEntry] = []
    for entry in entries:
        if not entry.evidence_ids:
            continue
        items = [evidence[eid] for eid in entry.evidence_ids if eid in evidence]
        if len(items) != len(entry.evidence_ids):
            continue
        expected_times = {
            t
            for item in items
            if (t := _extract_event_time(item, claim=entry.description)) is not None
        }
        if expected_times and entry.ts_local not in expected_times:
            continue
        valid.append(entry)
    return valid
