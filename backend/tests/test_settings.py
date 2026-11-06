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
