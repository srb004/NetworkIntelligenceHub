"""DuckDB offline fallback backend (over exported gold/silver/reference parquet).

Where this sits in the flow:
    scripts/export_gold_parquet.py (Databricks -> data/parquet/<schema>/<table>.parquet)
    -> [this module, default constructor] -> nih.tools.* (same SQL as the
    Databricks backend).
    Unit tests -> [this module, `from_dataframes`] -> nih.tools.* (no disk,
    no real export needed).

What it does:
    Implements `DataBackend` over an in-memory DuckDB connection, exposing
    either (a) views over exported parquet files, matching the gold/silver/
    reference schema layout, or (b) directly-registered pandas DataFrames for
    tests.

Key domain notes:
    - A missing parquet file is logged as a warning and skipped, not fatal --
      lets a partial export still serve the tables that *are* present.
    - `from_dataframes` registers frames into a flat (unschemad) namespace;
      every tool module resolves table names through `backend.table(name)`,
      so it never hardcodes a schema-qualified string and works unchanged
      against either construction mode.
    - `query()` also runs `nih.data.base.normalize_timezone_columns` (for
      parity with `DatabricksBackend` -- DuckDB's own `fetchdf()` doesn't
      produce tz-aware columns in practice, but both backends must guarantee
      the same naive-wall-clock contract, not just happen to agree on it).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from nih.config.constants import SCHEMA_NAME_PREFIX
from nih.config.settings import Settings, get_settings
from nih.data.base import assert_read_only, normalize_timezone_columns
from nih.data.dialect import to_duckdb_params
from nih.data.errors import DataUnavailableError
from nih.data.tables import TABLE_MAP

logger = logging.getLogger(__name__)

# Serialises access to DuckDB connections across threads (see DuckDBBackend.query).
_QUERY_LOCK = threading.RLock()


class DuckDBBackend:
    """`DataBackend` implementation backed by an in-memory DuckDB connection."""

    def __init__(self, settings: Settings | None = None, parquet_dir: Path | None = None) -> None:
        """Open an in-memory DuckDB connection and register parquet-backed views.

        Args:
            settings: Application settings. Defaults to `get_settings()`.
            parquet_dir: Root directory holding `<schema_short>/<table>.parquet`
                files. Defaults to `settings.parquet_dir`.
        """
        self._settings = settings or get_settings()
        self._parquet_dir = (
            Path(parquet_dir) if parquet_dir is not None else self._settings.parquet_dir
        )
        self._con = duckdb.connect(":memory:")
        self._table_names: dict[str, str] = {}
        self._register_parquet_views()

    def _register_parquet_views(self) -> None:
        """Create a schema + view for every `TABLE_MAP` entry whose parquet file exists."""
        created_schemas: set[str] = set()
        for logical_name, ref in TABLE_MAP.items():
            schema_short = ref.schema.removeprefix(SCHEMA_NAME_PREFIX)
            parquet_path = self._parquet_dir / schema_short / f"{ref.table}.parquet"
            if not parquet_path.exists():
                logger.warning(
                    "parquet file missing, skipping view",
                    extra={"logical_name": logical_name, "path": str(parquet_path)},
                )
                continue

            if ref.schema not in created_schemas:
                self._con.execute(f"CREATE SCHEMA IF NOT EXISTS {ref.schema}")
                created_schemas.add(ref.schema)

            qualified = f"{ref.schema}.{ref.table}"
            escaped_path = str(parquet_path).replace("'", "''")
            self._con.execute(
                f"CREATE VIEW {qualified} AS SELECT * FROM read_parquet('{escaped_path}')"
            )
            self._table_names[logical_name] = qualified

    @classmethod
    def from_dataframes(cls, frames: Mapping[str, pd.DataFrame]) -> DuckDBBackend:
        """Build a backend over in-memory DataFrames, bypassing parquet entirely.

        Used by unit tests: each `{logical_name: df}` entry is registered as a
        flat (unschemad) DuckDB view named `logical_name`.

        Args:
            frames: Logical table name -> small fixture DataFrame.

        Returns:
            A `DuckDBBackend` with exactly the given tables available.
        """
        instance = cls.__new__(cls)
        instance._settings = get_settings()
        instance._parquet_dir = Path("data/parquet")
        instance._con = duckdb.connect(":memory:")
        instance._table_names = {}
        for logical_name, df in frames.items():
            instance._con.register(logical_name, df)
            instance._table_names[logical_name] = logical_name
        return instance

    def query(self, sql: str, params: Mapping[str, Any] | None = None) -> pd.DataFrame:
        """Run a read-only query against the registered views/frames.

        Args:
            sql: A single `SELECT`/`WITH` statement with `:name` bind markers.
            params: Values for each `:name` marker.

        Returns:
            The query result as a DataFrame.

        Raises:
            QueryNotAllowedError: If `sql` is not a single read-only statement.
            DataUnavailableError: If the query could not be executed.
        """
        assert_read_only(sql)
        statement = to_duckdb_params(sql)

        start = time.monotonic()
        try:
            # One DuckDB connection serves every thread (parallel LangGraph specialists,
            # the SSE worker, the Overview warm-up). DuckDB refuses concurrent calls on a
            # single connection ("Resource In Use Error: connection is busy"), which made
            # agent tool calls fail intermittently (seen 10 Nov). Queries take
            # milliseconds, so serialising them costs nothing noticeable.
            with _QUERY_LOCK:
                raw = self._con.execute(statement, dict(params or {})).fetchdf()
            frame = normalize_timezone_columns(raw)
        except duckdb.Error as exc:
            raise DataUnavailableError(f"DuckDB query failed: {exc}") from exc

        duration_ms = (time.monotonic() - start) * 1000
        logger.info(
            "DuckDB query complete",
            extra={"row_count": len(frame), "duration_ms": round(duration_ms, 1)},
        )
        return frame

    def table(self, logical_name: str) -> str:
        """Return the registered view/frame name for `logical_name`.

        Raises:
            DataUnavailableError: If `logical_name` has no parquet file
                registered (run `just export-parquet`) and wasn't supplied
                via `from_dataframes`.
        """
        try:
            return self._table_names[logical_name]
        except KeyError as exc:
            raise DataUnavailableError(
                f"table {logical_name!r} is not available in this DuckDB backend -- "
                "run `just export-parquet` or pass it via from_dataframes()"
            ) from exc

    def close(self) -> None:
        """Close the underlying DuckDB connection."""
        self._con.close()
