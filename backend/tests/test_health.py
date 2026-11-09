"""Tests for the GET /health endpoint.

Where this sits in the flow:
    Verifies nih.api.main serves a working health check with no secrets leaked.

What it does:
    Exercises the FastAPI app via TestClient and checks the response shape and
    that no secret-looking fields are present.
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from nih.api.main import app


def test_health_returns_ok_with_expected_shape() -> None:
    """GET /health should report app name, env, data backend, version, and LLM reachability."""
    client = TestClient(app)

    response = client.get("/health")

    assert response.status_code == 200
    body = response.json()
    assert body["app_name"] == "Network Intelligence Hub"
    assert body["data_backend"] in {"databricks", "duckdb"}
    assert "version" in body
    assert isinstance(body["llm_reachable"], bool)


def test_health_never_leaks_secret_fields() -> None:
    """GET /health must not expose tokens, API keys, or connection secrets."""
    client = TestClient(app)

    response = client.get("/health")

    body = response.json()
    forbidden_keys = {"databricks_token", "llm_api_key", "databricks_host"}
    assert forbidden_keys.isdisjoint(body.keys())
