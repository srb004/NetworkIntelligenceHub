"""Tests for nih.config.settings.

Where this sits in the flow:
    Verifies the Settings defaults and env-var overrides that every other
    subpackage relies on.

What it does:
    Checks that Settings loads sane defaults with no environment configured, and
    that NIH_-prefixed environment variables override them.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from nih.config.settings import _REPO_ROOT as REPO_ROOT
from nih.config.settings import DataBackend, LLMProvider, Settings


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


def test_default_env_file_is_absolute_and_anchored_at_repo_root() -> None:
    """The default env_file paths must be absolute, not CWD-relative.

    Every `just` recipe runs `cd backend && ...` before invoking Python, so a
    plain relative "." would resolve the wrong directory. The default must be
    pinned to the repo root via this module's own file location instead.
    """
    env_files = Settings.model_config["env_file"]

    assert env_files == (REPO_ROOT / ".env", REPO_ROOT / "backend" / ".env")
    assert all(Path(p).is_absolute() for p in env_files)
    # The repo root is the actual CLAUDE.md location -- confirms parents[4]
    # counted the right number of directories up from settings.py.
    assert (REPO_ROOT / "CLAUDE.md").exists()


def test_env_file_loads_regardless_of_current_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An absolute env_file path (as the default now is) loads correctly no
    matter what the process's CWD is -- a temp file, never the real .env."""
    fake_env = tmp_path / "fake_repo_root" / ".env"
    fake_env.parent.mkdir(parents=True)
    fake_env.write_text("NIH_APP_NAME=FromTempEnvFile\n", encoding="utf-8")

    unrelated_cwd = tmp_path / "somewhere_else"
    unrelated_cwd.mkdir()
    monkeypatch.chdir(unrelated_cwd)

    settings = Settings(_env_file=fake_env)

    assert settings.app_name == "FromTempEnvFile"


def test_blank_optional_env_values_are_treated_as_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    """A placeholder line left blank (e.g. `NIH_DATABRICKS_HOST=`) behaves like an omitted one."""
    monkeypatch.setenv("NIH_DATABRICKS_HOST", "")
    monkeypatch.setenv("NIH_DATABRICKS_HTTP_PATH", "")
    monkeypatch.setenv("NIH_DATABRICKS_TOKEN", "   ")
    monkeypatch.setenv("NIH_AZURE_OPENAI_ENDPOINT", "")

    settings = Settings(_env_file=None, databricks_warehouse_id="abc123")

    assert settings.databricks_host is None
    assert settings.databricks_token is None
    assert settings.azure_openai_endpoint is None
    # The "after" http_path derivation still runs, since the blank value is
    # cleared to None *before* it, not left as a literal empty string.
    assert settings.databricks_http_path == "/sql/1.0/warehouses/abc123"


def test_blank_optional_kwarg_values_are_treated_as_unset() -> None:
    """The same blank-to-None rule applies to values passed directly, not just via env."""
    settings = Settings(_env_file=None, llm_api_key="  ", powerbi_tenant_id="")

    assert settings.llm_api_key is None
    assert settings.powerbi_tenant_id is None


def test_non_blank_optional_values_are_unaffected() -> None:
    """A real (non-blank) value for one of these fields passes through untouched."""
    settings = Settings(_env_file=None, databricks_host="adb-example.azuredatabricks.net")

    assert settings.databricks_host == "adb-example.azuredatabricks.net"


def test_azure_openai_provider_and_settings_exist() -> None:
    """Step 0b: azure_openai is a selectable provider with its own settings."""
    settings = Settings(
        _env_file=None,
        llm_provider="azure_openai",
        azure_openai_endpoint="https://example.openai.azure.com/",
        azure_openai_chat_deployment="gpt-5-mini",
        azure_openai_embedding_deployment="text-embedding-3-small",
    )

    assert settings.llm_provider == LLMProvider.AZURE_OPENAI
    assert settings.azure_openai_api_version == "2025-01-01-preview"
    assert settings.azure_openai_chat_deployment == "gpt-5-mini"
    assert settings.azure_openai_embedding_deployment == "text-embedding-3-small"
