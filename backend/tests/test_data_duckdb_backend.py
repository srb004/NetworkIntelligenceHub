"""Tests for nih.data.duckdb_backend.

Where this sits in the flow:
    Verifies the DuckDB backend's `from_dataframes` fixture path (used by
    every other unit test in this suite) and its read-only guard delegation.

What it does:
    Checks that registered frames round-trip through `query()`, that
    `table()` raises a clear error for an unregistered logical name, and
    that the read-only guard still applies.
"""

from __future__ import annotations

import pandas as pd
import pytest

from nih.data.duckdb_backend import DuckDBBackend
from nih.data.errors import DataUnavailableError, QueryNotAllowedError


def test_from_dataframes_round_trips_a_tiny_frame() -> None:
    """A registered frame is queryable by its logical name."""
    df = pd.DataFrame({"site_id": ["MKC021"], "value": [1]})
    backend = DuckDBBackend.from_dataframes({"dim_site": df})

    result = backend.query(f"SELECT * FROM {backend.table('dim_site')}")

    assert result.to_dict("records") == [{"site_id": "MKC021", "value": 1}]


def test_table_raises_for_unregistered_logical_name() -> None:
    """A logical name with no parquet file and not passed to from_dataframes is a clear error."""
    backend = DuckDBBackend.from_dataframes({"dim_site": pd.DataFrame({"site_id": ["MKC021"]})})

    with pytest.raises(DataUnavailableError, match="fact_alarms"):
        backend.table("fact_alarms")


def test_query_rejects_non_select_sql() -> None:
    """The read-only guard applies to the DuckDB backend too."""
    backend = DuckDBBackend.from_dataframes({"dim_site": pd.DataFrame({"site_id": ["MKC021"]})})

    with pytest.raises(QueryNotAllowedError):
        backend.query("DELETE FROM dim_site")


def test_query_binds_named_parameters() -> None:
    """A ':name' marker binds to the given value, not a literal substitution."""
    backend = DuckDBBackend.from_dataframes(
        {"dim_site": pd.DataFrame({"site_id": ["MKC021", "MKC022"]})}
    )

    result = backend.query(
        f"SELECT * FROM {backend.table('dim_site')} WHERE site_id = :site_id",
        {"site_id": "MKC022"},
    )

    assert result["site_id"].tolist() == ["MKC022"]
