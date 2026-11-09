"""The `Evidence`/`ToolResult` contract every `nih.tools.*` function returns.

Where this sits in the flow:
    nih.data.* (DataFrame) -> [this module, via `make_evidence`] ->
    nih.tools.{network,transport,alarms,...} -> nih.agents (M5) -> the UI's
    evidence cards.

What it does:
    Defines the pydantic v2 models the tool layer's contract is built on, and
    the one helper (`make_evidence`) that builds an `Evidence` from a
    DataFrame, applying the row cap and truncation note consistently.

Key domain notes:
    - `summary` must state numbers with units (e.g. "R3 venue CSRs: max loss
      4.29% at 95% util; R4: 0.004%") so the UI can show *why*, not just a
      conclusion -- every tool module is responsible for writing one, this
      module only carries the field.
    - The 50-row cap lives in exactly one place (`make_evidence`): `row_count`
      always reflects the true row count, `rows` is capped, and a `notes`
      entry is appended only when truncation actually happened.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any, Literal, cast

import pandas as pd
from pydantic import BaseModel, Field

from nih.config.constants import MAX_EVIDENCE_ROWS

Verdict = Literal["supports", "contradicts", "neutral"]


def nan_to_none(value: Any) -> Any:
    """Convert a pandas/numpy null sentinel (`NaN`, `NaT`, `pd.NA`) to `None`.

    Any tool that builds a typed pydantic model directly from a DataFrame row
    (bypassing `make_evidence`'s generic NaN-safe `rows` path below) must pass
    every column through this first. A bare `NaN` handed to a `str`/`int`
    field raises a pydantic `ValidationError` instead of degrading to a
    legitimate missing value -- e.g. a NULL-joined id column, or an
    all-NULL column DuckDB/Spark can only type as a float.

    Args:
        value: A pandas scalar pulled from a DataFrame row.

    Returns:
        `None` if `value` is a null sentinel, else `value` unchanged.
    """
    if value is None:
        return None
    try:
        if value != value:  # NaN/NaT are the only values unequal to themselves
            return None
    except TypeError:
        pass
    return value


def opt_str(value: Any) -> str | None:
    """`nan_to_none`, then coerce to `str` -- for an optional id/text field."""
    value = nan_to_none(value)
    return None if value is None else str(value)


def opt_float(value: Any) -> float | None:
    """`nan_to_none`, then coerce to `float` -- for an optional numeric field."""
    value = nan_to_none(value)
    return None if value is None else float(value)


class TimeWindow(BaseModel):
    """An inclusive `[start, end]` time range a piece of evidence covers."""

    start: datetime
    end: datetime


class Evidence(BaseModel):
    """One citable piece of evidence returned by a `nih.tools` function."""

    evidence_id: str
    tool_name: str
    title: str
    summary: str
    verdict: Verdict | None = None
    rows: list[dict[str, Any]]
    row_count: int
    columns: list[str]
    source_tables: list[str]
    query_id: str | None = None
    time_window: TimeWindow | None = None
    as_of: datetime
    generated_at: datetime
    notes: list[str] = Field(default_factory=list)


class ToolResult(BaseModel):
    """The return type of every `nih.tools.*` public function."""

    evidence: list[Evidence] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def empty_result_with_warning(warning: str) -> ToolResult:
    """Build a `ToolResult` with no evidence and one warning.

    Every `nih.tools.*` function returns this (never raises) when the
    underlying data is simply unavailable (`DataUnavailableError`) -- an
    empty result is a normal, expected outcome for a demo tool, not a bug.

    Args:
        warning: A short, human-readable explanation.

    Returns:
        A `ToolResult` with `evidence=[]` and `warnings=[warning]`.
    """
    return ToolResult(evidence=[], warnings=[warning])


def make_evidence(
    *,
    evidence_id: str,
    tool_name: str,
    title: str,
    summary: str,
    df: pd.DataFrame,
    source_tables: Sequence[str],
    as_of: datetime,
    time_window: TimeWindow | None = None,
    verdict: Verdict | None = None,
    query_id: str | None = None,
    extra_notes: Sequence[str] = (),
) -> Evidence:
    """Build an `Evidence` from a result DataFrame, applying the row cap.

    Args:
        evidence_id: Stable id for this evidence item, e.g.
            "get_sw_footprint:7.5.0:2026-10-30T19:15:00".
        tool_name: The calling tool function's name, e.g. "get_sw_footprint".
        title: Short human-readable title for the evidence card.
        summary: 1-2 plain sentences with numbers and units.
        df: The query result to cite.
        source_tables: Logical table names the evidence was drawn from.
        as_of: The replay clock this evidence was computed at.
        time_window: The time range covered, if any.
        verdict: Whether this evidence supports/contradicts/is neutral to the
            hypothesis under test, if applicable.
        query_id: An approved query-library id (e.g. "Q01"), if this evidence
            maps to one.
        extra_notes: Any additional notes to prepend before the (possible)
            truncation note.

    Returns:
        A fully-populated `Evidence`.
    """
    row_count = len(df)
    # Replace pandas' null sentinels (NaN, NaT, pd.NA) with plain None so
    # masked/missing fields serialize as JSON null, not an invalid "NaN"
    # literal, once this reaches the API layer (M6).
    capped = (
        df.head(MAX_EVIDENCE_ROWS).astype(object).where(df.head(MAX_EVIDENCE_ROWS).notna(), None)
    )

    notes = list(extra_notes)
    if row_count > MAX_EVIDENCE_ROWS:
        notes.append(f"showing first {MAX_EVIDENCE_ROWS} of {row_count} rows")

    return Evidence(
        evidence_id=evidence_id,
        tool_name=tool_name,
        title=title,
        summary=summary,
        verdict=verdict,
        rows=cast("list[dict[str, Any]]", capped.to_dict("records")),
        row_count=row_count,
        columns=list(df.columns),
        source_tables=list(source_tables),
        query_id=query_id,
        time_window=time_window,
        as_of=as_of,
        generated_at=datetime.now(),
        notes=notes,
    )
