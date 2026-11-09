"""The `DataBackend` protocol and the shared read-only SQL guard.

Where this sits in the flow:
    nih.data.{databricks,duckdb_backend} implement this protocol ->
    nih.data.factory picks one -> [this module's `assert_read_only`] runs
    inside every backend's `query()` -> nih.tools.* calls `backend.query(...)`.

What it does:
    Defines the minimal interface every backend must satisfy, plus the one
    guard that rejects anything but a single read-only SELECT/CTE statement.

Key domain notes:
    - Only a `Protocol`, not an ABC: `DatabricksBackend`/`DuckDBBackend`/
      `CachingBackend` satisfy it structurally, with no shared base class.
    - Parameter binding vs. identifier interpolation: `backend.table(name)`
      returns a fully-qualified identifier string (schema+table resolved
      from the fixed, internal `nih.data.tables.TABLE_MAP` -- never user
      input), which every tool module f-string-splices into its SQL's `FROM`
      clause. That is identifier qualification, not data-value
      interpolation, and is the one place this codebase allows string
      splicing into SQL. Every *data value* (a site_id, a timestamp, a
      threshold) must instead go through the `:name` bind-parameter path --
      see `nih.data.dialect` for how `:name` is translated per backend.
    - `assert_read_only` doesn't just check the leading keyword: Databricks
      SQL allows a `WITH ...` CTE prefix in front of a data-modifying
      statement (`WITH t AS (...) INSERT INTO ...`), so every forbidden
      keyword is scanned for across the *whole* statement -- but only after
      string literals and comments are masked out, so a `SELECT` whose
      string literal happens to contain a word like "delete" is unaffected.
    - `normalize_timezone_columns`: every `*_local`/`*_utc` column in this
      dataset is a plain wall-clock value (nih.tools.asof's naive-datetime
      convention) -- every backend's `query()` runs this before returning,
      so a connector/warehouse that tags a TIMESTAMP column with a timezone
      (confirmed: Databricks' Arrow result format tags every TIMESTAMP
      column "Etc/UTC", which pandas then infers as a native tz-aware
      `datetime64[us, UTC]` column) can never leak a tz-aware value into a
      tool -- every `as_of` comparison in `nih.tools.asof` compares against a
      naive datetime, and pandas raises `TypeError` outright on a naive/aware
      comparison rather than silently misbehaving.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Protocol, runtime_checkable

import pandas as pd

from nih.data.errors import QueryNotAllowedError

_ALLOWED_LEADING_KEYWORDS = ("SELECT", "WITH")

# Data-modifying/DDL/session/admin keywords that must never appear in a tool
# query, even behind a leading `WITH` CTE (Databricks SQL permits
# `WITH ... INSERT/UPDATE/DELETE/MERGE ...`). Checked as whole words only
# (via \b), so this never false-positives on an identifier that merely
# contains one as a substring (e.g. "created_by", "OFFSET").
_FORBIDDEN_KEYWORDS = (
    "INSERT",
    "UPDATE",
    "DELETE",
    "MERGE",
    "DROP",
    "ALTER",
    "CREATE",
    "TRUNCATE",
    "GRANT",
    "REVOKE",
    "COPY",
    "OPTIMIZE",
    "VACUUM",
    "CALL",
    "SET",
)
_FORBIDDEN_KEYWORDS_RE = re.compile(
    r"\b(?:" + "|".join(_FORBIDDEN_KEYWORDS) + r")\b", re.IGNORECASE
)

# Matches (in priority order at each position) a single-quoted string
# literal, a double-quoted identifier, a line comment, or a block comment --
# each using its own closing-delimiter rule (`''`/`""` doubling for
# literals) so the match always spans the whole literal/comment, never stops
# partway through one. Used to blank these out before the keyword scan.
_LITERAL_OR_COMMENT_RE = re.compile(
    r"'(?:''|[^'])*'" r'|"(?:""|[^"])*"' r"|--[^\n]*" r"|/\*.*?\*/",
    re.DOTALL,
)

# Strips a single optional trailing semicolon (and surrounding whitespace)
# before the read-only check -- a lone trailing ';' is normal SQL hygiene,
# not an attempt at a second statement.
_TRAILING_SEMICOLON_RE = re.compile(r";\s*$")


def _mask_literals_and_comments(sql: str) -> str:
    """Replace every string literal/quoted identifier/comment with spaces.

    Preserves the original length and layout (so the trailing-semicolon
    check and error messages still line up) while making sure nothing
    inside a literal or comment can be mistaken for a SQL keyword.

    Args:
        sql: The raw SQL text.

    Returns:
        `sql` with every match of `_LITERAL_OR_COMMENT_RE` blanked out.
    """
    return _LITERAL_OR_COMMENT_RE.sub(lambda m: " " * len(m.group(0)), sql)


@runtime_checkable
class DataBackend(Protocol):
    """Read-only query interface implemented by every `nih.data` backend."""

    def query(self, sql: str, params: Mapping[str, Any] | None = None) -> pd.DataFrame:
        """Run a read-only SQL query and return the result as a DataFrame.

        Args:
            sql: A single `SELECT`/`WITH` statement using `:name`
                bind-parameter markers.
            params: Values for each `:name` marker in `sql`.

        Returns:
            The query result.

        Raises:
            QueryNotAllowedError: If `sql` is not a single read-only statement.
            DataUnavailableError: If the query cannot be executed (connection
                failure, unknown table, etc.).
        """
        ...

    def table(self, logical_name: str) -> str:
        """Return the fully-qualified identifier for a logical table name.

        Args:
            logical_name: Short name from `nih.data.tables.TABLE_MAP`, e.g.
                "fact_alarms".

        Returns:
            A backend-appropriate qualified identifier, e.g.
            ``` `dbx_migration_poc`.`nih_gold`.`fact_alarms` ``` on Databricks
            or `nih_gold.fact_alarms` on DuckDB.
        """
        ...

    def close(self) -> None:
        """Release any held connection/resources."""
        ...


def assert_read_only(sql: str) -> None:
    """Reject any SQL that is not a single, purely read-only `SELECT`/`WITH` statement.

    Step 1: mask out string literals, quoted identifiers, and comments, so
        their contents can never be mistaken for SQL syntax.
    Step 2: strip whitespace and one optional trailing semicolon.
    Step 3: reject if a ';' remains anywhere inside (a second statement).
    Step 4: reject if the first keyword isn't SELECT or WITH.
    Step 5: reject if any data-modifying/DDL/session/admin keyword
        (`_FORBIDDEN_KEYWORDS`) appears anywhere in the statement -- not just
        the leading keyword -- since Databricks SQL allows a `WITH` CTE
        prefix in front of e.g. `INSERT`/`DELETE`/`MERGE`.

    Args:
        sql: The SQL string to check.

    Raises:
        QueryNotAllowedError: If `sql` fails any of the checks above.
    """
    masked = _mask_literals_and_comments(sql.strip())
    masked = _TRAILING_SEMICOLON_RE.sub("", masked)

    if ";" in masked:
        raise QueryNotAllowedError(
            "multi-statement SQL is not allowed (found ';' before the end of the query)"
        )

    first_word = masked.split(None, 1)[0].upper() if masked.strip() else ""
    if first_word not in _ALLOWED_LEADING_KEYWORDS:
        raise QueryNotAllowedError(
            f"only SELECT/WITH statements are allowed, got SQL starting with {first_word!r}"
        )

    forbidden_match = _FORBIDDEN_KEYWORDS_RE.search(masked)
    if forbidden_match:
        raise QueryNotAllowedError(
            f"disallowed keyword {forbidden_match.group(0)!r} found in SQL -- only "
            "read-only SELECT/WITH queries (no INSERT/UPDATE/DELETE/MERGE/DDL/etc.) are allowed"
        )


def normalize_timezone_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Convert every tz-aware datetime column to naive wall-clock.

    Every backend's `query()` must call this on its result before returning
    it, so no tool (or `nih.tools.asof` filter/mask function) ever receives a
    tz-aware timestamp -- this dataset's `*_local`/`*_utc` columns are always
    naive wall-clock values by convention (see `nih.tools.asof`).

    Args:
        df: A query result, possibly containing tz-aware `datetime64` columns.

    Returns:
        `df` unchanged (no copy) if no column is tz-aware; otherwise a copy
        with every tz-aware column converted to UTC, then made naive --
        preserving the correct wall-clock digits even if a column were ever
        tagged with a non-UTC zone, not merely stripping whatever tag is
        present.
    """
    tz_columns = [col for col in df.columns if isinstance(df[col].dtype, pd.DatetimeTZDtype)]
    if not tz_columns:
        return df

    out = df.copy()
    for column in tz_columns:
        out[column] = out[column].dt.tz_convert("UTC").dt.tz_localize(None)
    return out
