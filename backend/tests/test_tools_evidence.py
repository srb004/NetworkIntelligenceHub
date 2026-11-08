"""Tests for nih.tools.evidence.

Where this sits in the flow:
    Verifies the one place every tool builds its `Evidence`: the 50-row cap,
    the truncation note, null-sentinel sanitisation, and `ToolResult`'s
    default empty-warnings shape.

What it does:
    Builds small/large DataFrames and checks `make_evidence`'s output shape.
"""

from __future__ import annotations

from datetime import datetime

import numpy as np
import pandas as pd

from nih.config.constants import MAX_EVIDENCE_ROWS
from nih.tools.evidence import ToolResult, empty_result_with_warning, make_evidence


def test_make_evidence_caps_rows_but_keeps_true_row_count() -> None:
    """Rows beyond MAX_EVIDENCE_ROWS are capped, but row_count reflects the full total."""
    df = pd.DataFrame({"x": range(MAX_EVIDENCE_ROWS + 20)})

    evidence = make_evidence(
        evidence_id="e1",
        tool_name="test_tool",
        title="t",
        summary="s",
        df=df,
        source_tables=["t"],
        as_of=datetime(2026, 10, 30, 19, 15),
    )

    assert evidence.row_count == MAX_EVIDENCE_ROWS + 20
    assert len(evidence.rows) == MAX_EVIDENCE_ROWS
    assert any("50 of 70" in note for note in evidence.notes)


def test_make_evidence_no_truncation_note_under_cap() -> None:
    """A small DataFrame produces no truncation note."""
    df = pd.DataFrame({"x": [1, 2, 3]})

    evidence = make_evidence(
        evidence_id="e2",
        tool_name="test_tool",
        title="t",
        summary="s",
        df=df,
        source_tables=["t"],
        as_of=datetime(2026, 10, 30, 19, 15),
    )

    assert evidence.row_count == 3
    assert len(evidence.rows) == 3
    assert evidence.notes == []


def test_make_evidence_replaces_nan_and_nat_with_none() -> None:
    """Pandas null sentinels (NaN, NaT) serialize as plain None, not an invalid float."""
    df = pd.DataFrame({"a": [1.0, np.nan], "b": [pd.Timestamp("2026-10-30"), pd.NaT]})

    evidence = make_evidence(
        evidence_id="e3",
        tool_name="test_tool",
        title="t",
        summary="s",
        df=df,
        source_tables=["t"],
        as_of=datetime(2026, 10, 30, 19, 15),
    )

    assert evidence.rows[1]["a"] is None
    assert evidence.rows[1]["b"] is None


def test_tool_result_defaults_to_empty_evidence_and_warnings() -> None:
    """A bare `ToolResult()` has empty lists, not None, for both fields."""
    result = ToolResult()

    assert result.evidence == []
    assert result.warnings == []


def test_empty_result_with_warning_shape() -> None:
    """The standard "no data" result: no evidence, exactly one warning."""
    result = empty_result_with_warning("no rows visible")

    assert result.evidence == []
    assert result.warnings == ["no rows visible"]
