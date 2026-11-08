"""Error types raised by the `nih.data` backend layer.

Where this sits in the flow:
    nih.data.{databricks,duckdb_backend} -> [this module] -> nih.tools.*.

What it does:
    Defines the small, specific exception hierarchy every backend and tool
    relies on. The three error types are deliberately NOT interchangeable:

Key domain notes:
    - `DataUnavailableError` is an expected, recoverable outcome (no rows, a
      missing table, a transient connection issue). Every tool function in
      `nih.tools` catches this and converts it into an empty `ToolResult` plus
      a warning -- a tool never raises for "no data found".
    - `LeakageGuardError` and `QueryNotAllowedError` are safety bugs, not
      recoverable outcomes. Tool functions must let these propagate
      uncaught -- catching them would silently hide an as_of leak or an
      unsafe query, which defeats the entire point of this milestone.
"""

from __future__ import annotations


class NihDataError(Exception):
    """Base class for every error raised by `nih.data`."""


class DataUnavailableError(NihDataError):
    """No data could be returned for a request (empty result, bad connection).

    Caught inside `nih.tools.*` functions and converted into an empty
    `ToolResult` with a warning -- never re-raised to the agent layer.
    """


class LeakageGuardError(NihDataError):
    """An as_of safety invariant was violated.

    Reserved for defense-in-depth checks in `nih.tools.asof` (e.g. a caller
    passing an as_of that would make a static/always-visible lookup leak
    future data through an unexpected path). Must never be caught by a tool
    function -- it indicates a bug that would otherwise let the demo "cheat".
    """


class QueryNotAllowedError(NihDataError):
    """A SQL statement failed the read-only guard (`nih.data.base.assert_read_only`).

    Raised for anything that isn't a single `SELECT`/`WITH` statement. Must
    never be caught by a tool function -- it indicates an attempt to run
    unsafe SQL, which must always fail loudly.
    """
