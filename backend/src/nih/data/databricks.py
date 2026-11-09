"""Databricks SQL warehouse backend.

Where this sits in the flow:
    nih.config.settings -> [this module] -> Databricks SQL warehouse
    (dbx_migration_poc.{nih_gold,nih_silver,nih_reference}) -> nih.tools.*.

What it does:
    Implements `DataBackend` against `databricks-sql-connector`, authenticating
    via the Databricks SDK's OAuth `Config(profile=...)` credentials provider
    (the existing, already-logged-in `CD_Cluster` CLI profile) by default, with
    an optional personal-access-token fallback.

Key domain notes:
    - `nih_eval` is never reachable here: this backend only ever resolves
      identifiers through `nih.data.tables.TABLE_MAP`, which has no entry for
      it (see CLAUDE.md hard rule 2 and docs/02_architecture.md).
    - Results are fetched via the plain DB-API `cursor.fetchall()` +
      `cursor.description`, not `fetchall_arrow` -- unrelated to `pyarrow`
      becoming a dependency in M4 (for `nih.rag`'s local parquet I/O only).
    - `query()` runs every result through
      `nih.data.base.normalize_timezone_columns` before returning: the
      connector's Arrow result format tags every TIMESTAMP column with a
      timezone (confirmed "Etc/UTC"), which pandas infers as a native
      tz-aware `datetime64[us, UTC]` column -- this dataset's `*_local`/
      `*_utc` columns are naive wall-clock values by convention, so a
      tz-aware column must never reach a tool (M4 regression, found and
      fixed centrally here and in `duckdb_backend.py`).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

import pandas as pd

from nih.config.settings import Settings, get_settings
from nih.data.base import assert_read_only, normalize_timezone_columns
from nih.data.dialect import to_databricks_params
from nih.data.errors import DataUnavailableError
from nih.data.tables import resolve

if TYPE_CHECKING:
    from databricks.sql.client import Connection

logger = logging.getLogger(__name__)

# A connection-level failure is retried once (close + reopen) before giving
# up -- enough for the odd idle-timeout drop during a demo, without building
# a full connection pool for what is a single-session local/demo backend.
_MAX_CONNECT_ATTEMPTS = 2


class DatabricksBackend:
    """`DataBackend` implementation backed by a Databricks SQL warehouse."""

    def __init__(self, settings: Settings | None = None) -> None:
        """Create a backend; the connection is opened lazily on first query.

        Args:
            settings: Application settings. Defaults to `get_settings()`.
        """
        self._settings = settings or get_settings()
        # One connection PER THREAD. databricks-sql-connector connections are not
        # safe to share across threads (PEP 249 threadsafety=1), and the app does
        # query from several threads: parallel LangGraph specialists, the SSE
        # worker thread and the Overview warm-up thread (fix, 9 Nov).
        self._local = threading.local()

    def _resolve_connect_kwargs(self) -> dict[str, Any]:
        """Build the keyword arguments for `databricks.sql.connect`.

        Step 1: if a personal access token is configured, use it directly
            (fallback path; requires `databricks_host` to also be set).
        Step 2: otherwise, authenticate via the Databricks SDK's OAuth
            `Config(profile=...)`, passing its `.authenticate` header
            factory as the connector's `credentials_provider`.

        Returns:
            Keyword arguments ready to pass to `databricks.sql.connect`.

        Raises:
            DataUnavailableError: If neither a token nor a resolvable OAuth
                profile/host is available.
        """
        settings = self._settings

        if settings.databricks_token is not None:
            if not settings.databricks_host:
                raise DataUnavailableError(
                    "NIH_DATABRICKS_TOKEN is set but NIH_DATABRICKS_HOST is not"
                )
            return {
                "server_hostname": settings.databricks_host,
                "http_path": settings.databricks_http_path,
                "access_token": settings.databricks_token.get_secret_value(),
                "catalog": settings.databricks_catalog,
            }

        try:
            from databricks.sdk.core import Config
        except ImportError as exc:  # pragma: no cover - dependency always installed
            raise DataUnavailableError("databricks-sdk is not installed") from exc

        try:
            cfg = (
                Config(profile=settings.databricks_profile)
                if settings.databricks_profile
                else Config()
            )
        except Exception as exc:
            raise DataUnavailableError(
                f"failed to load Databricks OAuth profile {settings.databricks_profile!r}: {exc}"
            ) from exc

        host = settings.databricks_host or cfg.host
        if not host:
            raise DataUnavailableError(
                "no Databricks host configured (set NIH_DATABRICKS_HOST or a profile with a host)"
            )

        return {
            "server_hostname": host.removeprefix("https://").removesuffix("/"),
            "http_path": settings.databricks_http_path,
            "credentials_provider": lambda: cfg.authenticate,
            "catalog": settings.databricks_catalog,
        }

    @property
    def _connection(self) -> Connection | None:
        """This thread's connection, if one is open."""
        return getattr(self._local, "connection", None)

    @_connection.setter
    def _connection(self, value: Connection | None) -> None:
        self._local.connection = value

    def _connect(self) -> Connection:
        """Open (or return this thread's existing) Databricks SQL connection."""
        if self._connection is not None:
            return self._connection

        import databricks.sql as dbsql

        kwargs = self._resolve_connect_kwargs()
        logger.info(
            "opening Databricks SQL connection",
            extra={"warehouse_http_path": kwargs.get("http_path")},
        )
        self._connection = dbsql.connect(**kwargs)
        return self._connection

    def query(self, sql: str, params: Mapping[str, Any] | None = None) -> pd.DataFrame:
        """Run a read-only query against the Databricks SQL warehouse.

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
        statement = to_databricks_params(sql)

        start = time.monotonic()
        for attempt in range(1, _MAX_CONNECT_ATTEMPTS + 1):
            try:
                connection = self._connect()
                with connection.cursor() as cursor:
                    cursor.execute(statement, parameters=dict(params or {}))
                    columns = [d[0] for d in cursor.description] if cursor.description else []
                    rows = cursor.fetchall()
                break
            except Exception as exc:
                self.close()
                if attempt >= _MAX_CONNECT_ATTEMPTS:
                    raise DataUnavailableError(f"Databricks query failed: {exc}") from exc
                logger.warning("Databricks connection failed, retrying once", exc_info=exc)

        duration_ms = (time.monotonic() - start) * 1000
        frame = normalize_timezone_columns(pd.DataFrame(list(rows), columns=columns))
        logger.info(
            "Databricks query complete",
            extra={"row_count": len(frame), "duration_ms": round(duration_ms, 1)},
        )
        return frame

    def table(self, logical_name: str) -> str:
        """Return the fully-qualified, backtick-quoted identifier for `logical_name`."""
        ref = resolve(logical_name)
        return f"`{self._settings.databricks_catalog}`.`{ref.schema}`.`{ref.table}`"

    def close(self) -> None:
        """Close the underlying connection, if open."""
        if self._connection is not None:
            try:
                self._connection.close()
            finally:
                self._connection = None
