"""Tests for nih.data.cache.

Where this sits in the flow:
    Verifies the hand-rolled LRU+TTL query cache and its `CachingBackend`
    decorator, used by `nih.data.factory` when `query_cache_enabled` is true.

What it does:
    Checks eviction beyond `maxsize`, TTL expiry, key uniqueness across
    backend/params, and that `CachingBackend` only calls the wrapped backend
    once per distinct (sql, params).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import pandas as pd
import pytest

from nih.data.cache import CachingBackend, LRUQueryCache, _make_key


class _CountingBackend:
    """A fake `DataBackend` that counts how many times `query()` actually ran."""

    def __init__(self) -> None:
        self.call_count = 0

    def query(self, sql: str, params: Mapping[str, Any] | None = None) -> pd.DataFrame:
        self.call_count += 1
        return pd.DataFrame({"x": [1]})

    def table(self, logical_name: str) -> str:
        return logical_name

    def close(self) -> None:
        pass


def test_lru_cache_evicts_oldest_beyond_maxsize() -> None:
    """Inserting one more than `maxsize` evicts the least-recently-used entry."""
    cache = LRUQueryCache(maxsize=2, ttl_seconds=60)
    key_a = _make_key("B", "SELECT 1", {"a": 1})
    key_b = _make_key("B", "SELECT 2", {"a": 1})
    key_c = _make_key("B", "SELECT 3", {"a": 1})

    cache.put(key_a, pd.DataFrame({"x": [1]}))
    cache.put(key_b, pd.DataFrame({"x": [2]}))
    cache.put(key_c, pd.DataFrame({"x": [3]}))

    assert cache.get(key_a) is None
    assert cache.get(key_b) is not None
    assert cache.get(key_c) is not None


def test_lru_cache_respects_ttl(monkeypatch: pytest.MonkeyPatch) -> None:
    """An entry older than `ttl_seconds` is treated as a miss."""
    cache = LRUQueryCache(maxsize=10, ttl_seconds=5)
    key = _make_key("B", "SELECT 1", {})

    clock = {"now": 1000.0}
    monkeypatch.setattr("nih.data.cache.time.monotonic", lambda: clock["now"])
    cache.put(key, pd.DataFrame({"x": [1]}))

    clock["now"] += 10
    assert cache.get(key) is None


def test_cache_key_distinguishes_params_and_backend() -> None:
    """Same SQL with different params, or different backends, are different keys."""
    key_1 = _make_key("DuckDBBackend", "SELECT * FROM t WHERE a = :a", {"a": 1})
    key_2 = _make_key("DuckDBBackend", "SELECT * FROM t WHERE a = :a", {"a": 2})
    key_3 = _make_key("DatabricksBackend", "SELECT * FROM t WHERE a = :a", {"a": 1})

    assert key_1 != key_2
    assert key_1 != key_3


def test_caching_backend_hits_inner_backend_once_per_distinct_query() -> None:
    """Two identical `query()` calls hit the wrapped backend only once."""
    inner = _CountingBackend()
    cache = LRUQueryCache(maxsize=10, ttl_seconds=60)
    backend = CachingBackend(inner, cache)

    backend.query("SELECT 1", {"a": 1})
    backend.query("SELECT 1", {"a": 1})
    backend.query("SELECT 1", {"a": 2})

    assert inner.call_count == 2


def test_caching_backend_returns_independent_copies() -> None:
    """Mutating a returned frame must never corrupt the cached entry."""
    inner = _CountingBackend()
    cache = LRUQueryCache(maxsize=10, ttl_seconds=60)
    backend = CachingBackend(inner, cache)

    first = backend.query("SELECT 1")
    first["x"] = 999
    second = backend.query("SELECT 1")

    assert second["x"].iloc[0] == 1
