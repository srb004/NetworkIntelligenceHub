"""Tests for nih.config.settings.

Where this sits in the flow:
    Verifies the Settings defaults and env-var overrides that every other
    subpackage relies on.

What it does:
    Checks that Settings loads sane defaults with no environment configured, and
    that NIH_-prefixed environment variables override them.
"""

from __future__ import annotations

import pytest

from nih.config.settings import DataBackend, Settings


def test_settings_defaults() -> None:
    """Settings should load with safe local defaults when nothing is configured."""
    settings = Settings(_env_file=None)

    assert settings.app_name == "Network Intelligence Hub"
    assert settings.data_backend == DataBackend.DUCKDB
    assert settings.databricks_token is None
    assert settings.replay_default_as_of == "2026-10-30T19:15:00"


def test_databricks_catalog_defaults_to_the_real_catalog() -> None:
    """databricks_catalog must be the actual UC catalog, not a schema name."""
    settings = Settings(_env_file=None)

    assert settings.databricks_catalog == "dbx_migration_poc"
    assert settings.databricks_profile == "CD_Cluster"
    assert settings.databricks_warehouse_id == "0419731c9b641b8d"


def test_databricks_http_path_derived_from_warehouse_id() -> None:
    """With no explicit http_path, it's derived from the warehouse id."""
    settings = Settings(_env_file=None, databricks_warehouse_id="abc123", databricks_http_path=None)

    assert settings.databricks_http_path == "/sql/1.0/warehouses/abc123"


def test_databricks_http_path_explicit_value_is_not_overwritten() -> None:
    """An explicitly configured http_path always wins over the derived one."""
    settings = Settings(
        _env_file=None,
        databricks_warehouse_id="abc123",
        databricks_http_path="/sql/1.0/warehouses/explicit",
    )

    assert settings.databricks_http_path == "/sql/1.0/warehouses/explicit"


def test_settings_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    """NIH_-prefixed environment variables should override field defaults."""
    monkeypatch.setenv("NIH_DATA_BACKEND", "databricks")
    monkeypatch.setenv("NIH_LOG_LEVEL", "DEBUG")

    settings = Settings(_env_file=None)

    assert settings.data_backend == DataBackend.DATABRICKS
    assert settings.log_level == "DEBUG"


def test_secrets_not_in_repr() -> None:
    """Secret fields must never render in __repr__/str output."""
    settings = Settings(_env_file=None, databricks_token="super-secret-token")

    assert "super-secret-token" not in repr(settings)
