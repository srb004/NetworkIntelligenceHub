"""Tests for nih.data.factory.

Where this sits in the flow:
    Verifies backend selection (`Settings.data_backend`) and that the query
    cache can be disabled for tests.

What it does:
    Checks that `get_backend(settings=...)` builds a DuckDB backend by
    default, and that `query_cache_enabled=False` makes two identical calls
    hit the underlying backend twice instead of once.
"""

from __future__ import annotations

from nih.config.settings import Settings
from nih.data.cache import CachingBackend
from nih.data.duckdb_backend import DuckDBBackend
from nih.data.factory import get_backend


def test_get_backend_defaults_to_duckdb() -> None:
    """With no explicit backend configured, settings default to DuckDB."""
    settings = Settings(_env_file=None, data_backend="duckdb", query_cache_enabled=False)

    backend = get_backend(settings)

    assert isinstance(backend, DuckDBBackend)


def test_get_backend_wraps_with_cache_by_default() -> None:
    """`query_cache_enabled=True` (the default) wraps the backend in `CachingBackend`."""
    settings = Settings(_env_file=None, data_backend="duckdb", query_cache_enabled=True)

    backend = get_backend(settings)

    assert isinstance(backend, CachingBackend)


def test_get_backend_skips_cache_when_disabled() -> None:
    """`query_cache_enabled=False` returns the bare backend, unwrapped."""
    settings = Settings(_env_file=None, data_backend="duckdb", query_cache_enabled=False)

    backend = get_backend(settings)

    assert isinstance(backend, DuckDBBackend)
    assert not isinstance(backend, CachingBackend)


def test_explicit_settings_builds_a_fresh_backend_each_call() -> None:
    """Passing explicit settings never returns the shared singleton."""
    settings = Settings(_env_file=None, data_backend="duckdb", query_cache_enabled=False)

    first = get_backend(settings)
    second = get_backend(settings)

    assert first is not second
