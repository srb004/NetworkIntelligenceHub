"""Shared pytest fixtures for the nih backend test suite.

Where this sits in the flow:
    Used by `test_tools_asof.py` and any other test that wants to prove an
    `AsOfFilter`'s `where_sql` actually filters a DataFrame the way the SQL
    text implies, without standing up a full tool/backend stack.

What it does:
    `tmp_duckdb_frame` registers a DataFrame in a throwaway in-memory DuckDB
    connection and runs it through `asof.AsOfFilter.where_sql`/`params`,
    exercising the exact dialect translation (`nih.data.dialect`) every real
    tool query goes through.
"""

from __future__ import annotations

from collections.abc import Callable

import duckdb
import pandas as pd
import pytest

from nih.data.dialect import to_duckdb_params
from nih.tools.asof import AsOfFilter


@pytest.fixture
def tmp_duckdb_frame() -> Callable[[pd.DataFrame, AsOfFilter], pd.DataFrame]:
    """Return a helper that filters `df` by `filt` through a real DuckDB round-trip."""

    def _run(df: pd.DataFrame, filt: AsOfFilter) -> pd.DataFrame:
        con = duckdb.connect(":memory:")
        try:
            con.register("frame", df)
            sql = to_duckdb_params(f"SELECT * FROM frame WHERE {filt.where_sql}")
            return con.execute(sql, filt.params).fetchdf()
        finally:
            con.close()

    return _run
