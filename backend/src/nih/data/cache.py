"""In-process LRU+TTL cache for `DataBackend.query()` results.

Where this sits in the flow:
    nih.data.factory.get_backend() -> [this module, wrapping the chosen
    backend] -> nih.tools.* call `backend.query(...)` as usual, unaware
    caching is happening.

What it does:
    A small, hand-rolled (no new dependency) LRU cache keyed by
    (backend name, SQL text, sorted params), with a time-to-live so the demo
    stays fast on repeated tool calls without ever serving stale data for
    long. `CachingBackend` decorates any `DataBackend` so the concrete
    backends (`DatabricksBackend`/`DuckDBBackend`) stay cache-unaware.

Key domain notes:
    - Disabled via `Settings.query_cache_enabled=False` (nih.data.factory
      skips wrapping entirely) -- the mechanism used by every test that must
      prove a backend was actually hit twice.
    - `query()` always returns a `.copy()` of the cached DataFrame, on both
      the hit and miss path, so no caller can mutate a cached frame.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict
from collections.abc import Mapping
from typing import Any, NamedTuple

import pandas as pd

from nih.data.base import DataBackend

logger = logging.getLogger(__name__)

CacheKey = tuple[str, str, tuple[tuple[str, Any], ...]]


class _CacheEntry(NamedTuple):
    """One cached query result plus the monotonic time it was inserted."""

    frame: pd.DataFrame
    inserted_at: float


def _make_key(backend_name: str, sql: str, params: Mapping[str, Any] | None) -> CacheKey:
    """Build a hashable cache key from a backend name, SQL text, and params."""
    sorted_params = tuple(sorted((params or {}).items()))
    return (backend_name, sql, sorted_params)


class LRUQueryCache:
    """A size-bounded, time-to-live cache of `(backend, sql, params) -> DataFrame`."""

    def __init__(self, maxsize: int, ttl_seconds: float) -> None:
        """Create an empty cache.

        Args:
            maxsize: Maximum number of entries to retain; the oldest entry is
                evicted once a new one would exceed this.
            ttl_seconds: Seconds after which a cached entry is treated as a
                miss (and removed on next access).
        """
        self._maxsize = maxsize
        self._ttl_seconds = ttl_seconds
        self._entries: OrderedDict[CacheKey, _CacheEntry] = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: CacheKey) -> pd.DataFrame | None:
        """Return a cached frame for `key`, or `None` on a miss/expiry.

        A hit moves the entry to the most-recently-used end.
        """
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return None
            if time.monotonic() - entry.inserted_at > self._ttl_seconds:
                del self._entries[key]
                return None
            self._entries.move_to_end(key)
            return entry.frame

    def put(self, key: CacheKey, frame: pd.DataFrame) -> None:
        """Insert `frame` under `key`, evicting the oldest entry if over `maxsize`."""
        with self._lock:
            self._entries[key] = _CacheEntry(frame, time.monotonic())
            self._entries.move_to_end(key)
            while len(self._entries) > self._maxsize:
                self._entries.popitem(last=False)

    def clear(self) -> None:
        """Remove every cached entry."""
        with self._lock:
            self._entries.clear()


class CachingBackend:
    """Decorates any `DataBackend`, caching `query()` results.

    Implements the `DataBackend` protocol by delegating `table()`/`close()`
    straight through and caching `query()`.
    """

    def __init__(self, inner: DataBackend, cache: LRUQueryCache) -> None:
        """Wrap `inner` with `cache`.

        Args:
            inner: The concrete backend to delegate to on a cache miss.
            cache: The shared `LRUQueryCache` instance.
        """
        self._inner = inner
        self._cache = cache
        self._backend_name = type(inner).__name__

    def query(self, sql: str, params: Mapping[str, Any] | None = None) -> pd.DataFrame:
        """Return a cached result for `(sql, params)`, or fetch and cache one."""
        key = _make_key(self._backend_name, sql, params)
        cached = self._cache.get(key)
        if cached is not None:
            logger.debug("query cache hit", extra={"backend": self._backend_name})
            return cached.copy()

        frame = self._inner.query(sql, params)
        self._cache.put(key, frame)
        return frame.copy()

    def table(self, logical_name: str) -> str:
        """Delegate to the wrapped backend's `table()`."""
        return self._inner.table(logical_name)

    def close(self) -> None:
        """Delegate to the wrapped backend's `close()`."""
        self._inner.close()
