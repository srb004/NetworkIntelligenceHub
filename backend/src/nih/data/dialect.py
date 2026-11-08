"""Portable-SQL dialect adapter: the one place that knows Databricks vs DuckDB.

Where this sits in the flow:
    nih.tools.* write ONE SQL string with ':name' bind markers ->
    [this module] -> nih.data.{databricks,duckdb_backend}.query() ->
    the underlying driver.

What it does:
    Rewrites ':name' bind markers into whatever each backend's driver
    actually expects, so tool code never has to know the difference.

Key domain notes:
    - Databricks SQL's native parameter marker is already ':name' (passed as
      a dict via `cursor.execute(sql, parameters=params)`), so
      `to_databricks_params` is a no-op.
    - DuckDB's Python driver takes named parameters as '$name', so
      `to_duckdb_params` rewrites every ':name' to '$name'. A negative
      lookbehind keeps `col::INT`-style casts untouched (the second ':' in
      '::' is preceded by a ':', so the regex skips it).
    - INTERVAL arithmetic and date()/hour() dialect differences are
      deliberately NOT handled here: every "N days/hours before as_of" is
      computed in Python (`as_of - timedelta(...)`) and bound as an ordinary
      timestamp parameter, and tool SQL uses ANSI `CAST(col AS DATE)` /
      `EXTRACT(HOUR FROM col)` instead of Spark-only `date()`/`hour()` (seen
      in qih_telecom_synthetic_v1/reference/query_library.csv, which this
      codebase deliberately does not imitate for portability). That removes
      the friction entirely rather than adapting it here.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Any

# Matches ':name' but not '::' (a lookbehind ensures the colon isn't itself
# preceded by another colon, so 'x::INT' casts are left untouched).
_NAMED_PARAM_RE = re.compile(r"(?<!:):(\w+)")


def to_databricks_params(sql: str) -> str:
    """Return `sql` unchanged -- Databricks SQL's native marker is ':name'.

    Args:
        sql: SQL written with ':name' bind markers.

    Returns:
        The same SQL string, unmodified.
    """
    return sql


def to_duckdb_params(sql: str) -> str:
    """Rewrite ':name' bind markers to DuckDB's '$name' markers.

    Args:
        sql: SQL written with ':name' bind markers.

    Returns:
        The same SQL with every ':name' rewritten to '$name'; '::' casts are
        left untouched.
    """
    return _NAMED_PARAM_RE.sub(r"$\1", sql)


def in_clause(column: str, values: Sequence[str], param_prefix: str) -> tuple[str, dict[str, Any]]:
    """Build a portable `column IN (:p0, :p1, ...)` fragment for a list of values.

    Neither backend's named-parameter binding expands a single `:name` into
    a list for `IN (...)`, so this expands `values` into one bind marker per
    element instead -- still fully parameterized, never string-formatted.

    Args:
        column: The (internal, non-user-input) column name.
        values: The values to match against; must be non-empty.
        param_prefix: A short prefix making the generated parameter names
            unique within the caller's larger SQL statement, e.g. "site".

    Returns:
        A `(where_fragment, params)` pair, e.g.
        `("site_id IN (:site0, :site1)", {"site0": "S1", "site1": "S2"})`.

    Raises:
        ValueError: If `values` is empty.
    """
    if not values:
        raise ValueError(f"in_clause requires at least one value for column {column!r}")
    params = {f"{param_prefix}{i}": value for i, value in enumerate(values)}
    placeholders = ", ".join(f":{name}" for name in params)
    return f"{column} IN ({placeholders})", params
