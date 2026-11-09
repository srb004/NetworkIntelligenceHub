"""Tests for nih.data.databricks.

Where this sits in the flow:
    Verifies `DatabricksBackend`'s auth resolution (PAT fallback vs the
    default OAuth `Config(profile=...)` path) without making a real network
    call, by monkeypatching `databricks.sql.connect` and
    `databricks.sdk.core.Config`.

What it does:
    Checks that a configured `databricks_token` takes the PAT branch, that
    its absence takes the OAuth-profile branch, and that `query()` binds
    parameters rather than string-formatting them.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pandas as pd
import pytest

from nih.config.settings import Settings
from nih.data.databricks import DatabricksBackend


class _FakeCursor:
    """A minimal DB-API cursor stub recording the last `execute()` call."""

    captured: dict[str, Any] = {}
    rows: list[tuple[Any, ...]] = [(1,)]
    columns: list[str] = ["one"]

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *exc_info: object) -> None:
        pass

    def execute(self, statement: str, parameters: dict[str, Any] | None = None) -> None:
        _FakeCursor.captured = {"statement": statement, "parameters": parameters}

    @property
    def description(self) -> list[tuple[str]]:
        return [(name,) for name in _FakeCursor.columns]

    def fetchall(self) -> list[tuple[Any, ...]]:
        return _FakeCursor.rows


class _FakeConnection:
    """A minimal DB-API connection stub."""

    def cursor(self) -> _FakeCursor:
        return _FakeCursor()

    def close(self) -> None:
        pass


class _FakeOAuthConfig:
    """Stands in for `databricks.sdk.core.Config` -- no real auth/network."""

    def __init__(self, profile: str | None = None) -> None:
        self.profile = profile
        self.host = "adb-example.azuredatabricks.net"

    def authenticate(self) -> dict[str, str]:
        return {"Authorization": "Bearer fake"}


def test_query_uses_pat_when_token_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    """A configured `databricks_token` takes the access-token branch, not OAuth."""
    captured_kwargs: dict[str, Any] = {}

    def fake_connect(**kwargs: Any) -> _FakeConnection:
        captured_kwargs.update(kwargs)
        return _FakeConnection()

    monkeypatch.setattr("databricks.sql.connect", fake_connect)

    settings = Settings(
        _env_file=None,
        data_backend="databricks",
        databricks_host="adb-example.azuredatabricks.net",
        databricks_token="super-secret-pat",
    )
    backend = DatabricksBackend(settings)

    df = backend.query("SELECT 1 AS one")

    assert "access_token" in captured_kwargs
    assert "credentials_provider" not in captured_kwargs
    assert captured_kwargs["access_token"] == "super-secret-pat"
    assert df.to_dict("records") == [{"one": 1}]


def test_query_uses_oauth_profile_when_no_token(monkeypatch: pytest.MonkeyPatch) -> None:
    """With no token configured, the OAuth `Config(profile=...)` branch is used."""
    captured_kwargs: dict[str, Any] = {}

    def fake_connect(**kwargs: Any) -> _FakeConnection:
        captured_kwargs.update(kwargs)
        return _FakeConnection()

    monkeypatch.setattr("databricks.sql.connect", fake_connect)
    monkeypatch.setattr("databricks.sdk.core.Config", _FakeOAuthConfig)

    settings = Settings(
        _env_file=None,
        data_backend="databricks",
        databricks_token=None,
        databricks_profile="CD_Cluster",
    )
    backend = DatabricksBackend(settings)

    backend.query("SELECT 1 AS one")

    assert "credentials_provider" in captured_kwargs
    assert "access_token" not in captured_kwargs
    assert captured_kwargs["server_hostname"] == "adb-example.azuredatabricks.net"


def test_query_binds_parameters_not_string_formats(monkeypatch: pytest.MonkeyPatch) -> None:
    """An obviously-injection-shaped value must be bound, never concatenated into the SQL text."""
    _FakeCursor.captured = {}

    def fake_connect(**kwargs: Any) -> _FakeConnection:
        return _FakeConnection()

    monkeypatch.setattr("databricks.sql.connect", fake_connect)
    monkeypatch.setattr("databricks.sdk.core.Config", _FakeOAuthConfig)

    settings = Settings(_env_file=None, data_backend="databricks", databricks_profile="CD_Cluster")
    backend = DatabricksBackend(settings)

    injection_value = "x'); DROP TABLE fact_alarms; --"
    backend.query(
        "SELECT * FROM fact_alarms WHERE site_id = :site_id", {"site_id": injection_value}
    )

    assert injection_value not in _FakeCursor.captured["statement"]
    assert _FakeCursor.captured["parameters"] == {"site_id": injection_value}


def test_table_returns_fully_qualified_backtick_identifier() -> None:
    """`table()` resolves through nih.data.tables, qualified by the configured catalog."""
    settings = Settings(_env_file=None, data_backend="databricks", databricks_catalog="my_catalog")
    backend = DatabricksBackend(settings)

    assert backend.table("fact_alarms") == "`my_catalog`.`nih_gold`.`fact_alarms`"


def test_query_normalizes_tz_aware_columns_to_naive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A tz-aware TIMESTAMP column from the connector comes back naive, same wall clock."""

    def fake_connect(**kwargs: Any) -> _FakeConnection:
        return _FakeConnection()

    monkeypatch.setattr("databricks.sql.connect", fake_connect)
    monkeypatch.setattr("databricks.sdk.core.Config", _FakeOAuthConfig)
    monkeypatch.setattr(_FakeCursor, "columns", ["site_id", "actual_end_local"])
    monkeypatch.setattr(
        _FakeCursor,
        "rows",
        [("MKC021", datetime(2026, 6, 16, 4, 40, tzinfo=UTC))],
    )

    settings = Settings(_env_file=None, data_backend="databricks", databricks_profile="CD_Cluster")
    backend = DatabricksBackend(settings)

    df = backend.query("SELECT site_id, actual_end_local FROM fact_changes")

    assert not isinstance(df["actual_end_local"].dtype, pd.DatetimeTZDtype)
    assert df["actual_end_local"].iloc[0] == datetime(2026, 6, 16, 4, 40)
