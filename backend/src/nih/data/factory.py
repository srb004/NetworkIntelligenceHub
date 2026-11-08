"""Backend selection: `get_backend()` picks Databricks or DuckDB per settings.

Where this sits in the flow:
    nih.config.settings (data_backend) -> [this module] -> a cache-wrapped
    `DataBackend` -> nih.tools.* (via each tool's own `get_backend()` call).

What it does:
    Builds the concrete backend named by `Settings.data_backend`, wraps it in
    `CachingBackend` when `Settings.query_cache_enabled` is true, and caches
    one instance per process so tool calls across a single demo run share a
    connection (and its cache) rather than reconnecting every time.

Key domain notes:
    - Calling `get_backend()` with no arguments returns the process-wide
      singleton (built from `get_settings()`). Passing an explicit `settings`
      always builds a fresh, unshared backend -- this is what tests use to
      get an isolated instance without disturbing the singleton.
"""

from __future__ import annotations

import threading

from nih.config.settings import DataBackend as DataBackendChoice
from nih.config.settings import Settings, get_settings
from nih.data.base import DataBackend
from nih.data.cache import CachingBackend, LRUQueryCache
from nih.data.databricks import DatabricksBackend
from nih.data.duckdb_backend import DuckDBBackend

_singleton_lock = threading.Lock()
_singleton: DataBackend | None = None


def _build_backend(settings: Settings) -> DataBackend:
    """Construct a (possibly cache-wrapped) backend for `settings`."""
    backend: DataBackend
    if settings.data_backend == DataBackendChoice.DATABRICKS:
        backend = DatabricksBackend(settings)
    else:
        backend = DuckDBBackend(settings)

    if settings.query_cache_enabled:
        cache = LRUQueryCache(settings.query_cache_maxsize, settings.query_cache_ttl_seconds)
        backend = CachingBackend(backend, cache)

    return backend


def get_backend(settings: Settings | None = None) -> DataBackend:
    """Return a `DataBackend` selected by `settings.data_backend`.

    Args:
        settings: Explicit settings to build a fresh, unshared backend from.
            When omitted, returns the process-wide singleton built from
            `get_settings()`.

    Returns:
        A `DataBackend`, cache-wrapped unless `query_cache_enabled` is false.
    """
    global _singleton

    if settings is not None:
        return _build_backend(settings)

    with _singleton_lock:
        if _singleton is None:
            _singleton = _build_backend(get_settings())
        return _singleton


def reset_backend_cache() -> None:
    """Clear the process-wide backend singleton (test-only)."""
    global _singleton
    with _singleton_lock:
        _singleton = None
