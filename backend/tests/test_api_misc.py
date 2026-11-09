"""API tests for the small routers: /api/clock, /api/kb/search, /api/powerbi/config."""

from __future__ import annotations

from fastapi.testclient import TestClient

import nih.api.routers.kb as kb_module
from nih.api import main
from nih.tools.evidence import ToolResult, empty_result_with_warning

client = TestClient(main.app)


def test_get_clock_returns_default_and_demo_moments() -> None:
    """The clock endpoint returns a default as_of plus every configured demo moment."""
    response = client.get("/api/clock")

    assert response.status_code == 200
    body = response.json()
    assert body["default_as_of"]
    assert len(body["demo_moments"]) >= 1
    assert {"key", "label", "as_of", "description"} <= body["demo_moments"][0].keys()


def test_get_powerbi_config_defaults_to_null() -> None:
    """With no NIH_POWERBI_EMBED_URL configured, the route returns null, not an error."""
    response = client.get("/api/powerbi/config")

    assert response.status_code == 200
    assert response.json() == {"embed_url": None}


def test_kb_search_returns_empty_result_with_warning_when_nothing_matches(monkeypatch) -> None:
    """A query with no vault matches degrades to an empty, warning-carrying result."""

    def _fake_search(*_args: object, **_kwargs: object) -> ToolResult:
        return empty_result_with_warning("no knowledge-vault matches for 'nonsense'")

    monkeypatch.setattr(kb_module, "search_knowledge", _fake_search)

    response = client.get(
        "/api/kb/search", params={"q": "nonsense", "as_of": "2026-10-30T19:15:00"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["evidence"] == []
    assert body["warnings"]


def test_kb_document_unknown_id_returns_empty_result(monkeypatch) -> None:
    """An unknown doc_id degrades to an empty result, not a 404/500."""

    def _fake_get_document(*_args: object, **_kwargs: object) -> ToolResult:
        return empty_result_with_warning("unknown document id 'KV-999'")

    monkeypatch.setattr(kb_module, "get_document", _fake_get_document)

    response = client.get("/api/kb/document/KV-999", params={"as_of": "2026-10-30T19:15:00"})

    assert response.status_code == 200
    assert response.json()["evidence"] == []
