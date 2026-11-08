"""Tests for nih.data.dialect.

Where this sits in the flow:
    Verifies the one place that resolves Databricks-vs-DuckDB bind-parameter
    syntax, and the portable `IN (...)` clause builder every tool uses.

What it does:
    Checks ':name' -> '$name' rewriting (and that '::' casts survive), the
    Databricks no-op, and `in_clause`'s generated SQL/params.
"""

from __future__ import annotations

import pytest

from nih.data.dialect import in_clause, to_databricks_params, to_duckdb_params


def test_to_databricks_params_is_a_noop() -> None:
    """Databricks SQL's native marker is already ':name'."""
    sql = "SELECT * FROM t WHERE site_id = :site_id"
    assert to_databricks_params(sql) == sql


def test_to_duckdb_params_rewrites_named_markers() -> None:
    """':name' becomes '$name' for DuckDB."""
    sql = "SELECT * FROM t WHERE a = :x AND b = :y"
    assert to_duckdb_params(sql) == "SELECT * FROM t WHERE a = $x AND b = $y"


def test_to_duckdb_params_leaves_double_colon_casts_untouched() -> None:
    """A '::TYPE' cast is not mistaken for a bind marker."""
    sql = "SELECT util_out_pct::INT AS u FROM t WHERE a = :x"
    assert to_duckdb_params(sql) == "SELECT util_out_pct::INT AS u FROM t WHERE a = $x"


def test_in_clause_builds_one_placeholder_per_value() -> None:
    """Each value gets its own bind marker, never a single expanded list."""
    where_sql, params = in_clause("site_id", ["MKC021", "MKC022"], "site")

    assert where_sql == "site_id IN (:site0, :site1)"
    assert params == {"site0": "MKC021", "site1": "MKC022"}


def test_in_clause_rejects_empty_values() -> None:
    """An empty value list is a caller bug, not a valid 'match nothing' query."""
    with pytest.raises(ValueError, match="at least one value"):
        in_clause("site_id", [], "site")
