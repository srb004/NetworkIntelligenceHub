"""Tests for nih.data.base.

Where this sits in the flow:
    Verifies the read-only SQL guard every backend's `query()` runs first.

What it does:
    Checks that `assert_read_only` accepts single SELECT/WITH statements and
    rejects everything else (non-SELECT statements, multi-statement SQL, and
    a data-modifying statement hidden behind a leading `WITH` CTE -- which
    Databricks SQL permits, e.g. `WITH ... INSERT ...`), while still allowing
    a SELECT whose string literal merely contains a forbidden keyword as text.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd
import pytest

from nih.data.base import assert_read_only, normalize_timezone_columns
from nih.data.errors import QueryNotAllowedError


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM fact_alarms",
        "  select 1  ",
        "SELECT 1;",
        "WITH t AS (SELECT 1 AS x) SELECT * FROM t",
    ],
)
def test_assert_read_only_allows_select_and_with(sql: str) -> None:
    """A single SELECT or WITH statement (with an optional trailing ';') passes."""
    assert_read_only(sql)  # should not raise


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM fact_alarms",
        "DROP TABLE fact_alarms",
        "INSERT INTO fact_alarms VALUES (1)",
        "UPDATE fact_alarms SET x = 1",
    ],
)
def test_assert_read_only_rejects_non_select(sql: str) -> None:
    """Anything that isn't SELECT/WITH is rejected."""
    with pytest.raises(QueryNotAllowedError):
        assert_read_only(sql)


def test_assert_read_only_rejects_multi_statement() -> None:
    """A second statement after the first is rejected, even if both are SELECTs."""
    with pytest.raises(QueryNotAllowedError):
        assert_read_only("SELECT 1; SELECT 2")


def test_assert_read_only_rejects_insert_hidden_behind_a_with_cte() -> None:
    """Databricks SQL allows `WITH ... INSERT ...`; a leading-keyword-only check would miss this."""
    with pytest.raises(QueryNotAllowedError, match="INSERT"):
        assert_read_only("WITH t AS (SELECT 1 AS x) INSERT INTO fact_alarms SELECT * FROM t")


def test_assert_read_only_rejects_lowercase_forbidden_keyword() -> None:
    """The keyword scan is case-insensitive, same as the leading-keyword check."""
    with pytest.raises(QueryNotAllowedError, match="(?i)delete"):
        assert_read_only("with t as (select 1 as x) delete from fact_alarms")


def test_assert_read_only_allows_forbidden_word_inside_a_string_literal() -> None:
    """A SELECT whose string literal contains the word 'delete' is a plain read, not a write."""
    assert_read_only("SELECT * FROM fact_alarms WHERE additional_text = 'please delete this'")


def test_normalize_timezone_columns_strips_tz_preserving_wall_clock() -> None:
    """A tz-aware column (as Databricks' Arrow format produces) becomes naive, same digits."""
    df = pd.DataFrame(
        {
            "actual_end_local": [
                datetime(2026, 6, 16, 4, 40, tzinfo=UTC),
                datetime(2026, 10, 27, 3, 38, tzinfo=UTC),
            ],
            "site_id": ["MKC021", "MKC022"],
        }
    )
    assert isinstance(df["actual_end_local"].dtype, pd.DatetimeTZDtype)

    out = normalize_timezone_columns(df)

    assert not isinstance(out["actual_end_local"].dtype, pd.DatetimeTZDtype)
    assert out["actual_end_local"].tolist() == [
        datetime(2026, 6, 16, 4, 40),
        datetime(2026, 10, 27, 3, 38),
    ]
    # A naive-datetime comparison -- exactly what asof.py's mask functions do --
    # must no longer raise TypeError.
    assert (out["actual_end_local"] > datetime(2026, 1, 1)).all()


def test_normalize_timezone_columns_is_a_no_op_when_nothing_is_tz_aware() -> None:
    """A DataFrame with no tz-aware column is returned unchanged (no copy)."""
    df = pd.DataFrame({"site_id": ["MKC021"], "value": [1]})

    out = normalize_timezone_columns(df)

    assert out is df
