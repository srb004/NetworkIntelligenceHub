"""API tests for /api/overview and /api/incidents against the real exported parquet.

Marked `integration` (like `test_detect_integration.py`) since both routes call
`get_backend()` directly (no FastAPI `Depends` override point) and need the
real `data/parquet/` export from `just export-parquet` to return real rows.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from nih.api import main
from nih.data.errors import DataUnavailableError
from nih.data.factory import get_backend

pytestmark = pytest.mark.integration

client = TestClient(main.app)


@pytest.fixture(scope="module", autouse=True)
def _require_parquet_export() -> None:
    """Skip this module if `just export-parquet` hasn't been run."""
    try:
        get_backend().table("mart_network_health_15m")
    except DataUnavailableError as exc:
        pytest.skip(f"parquet export not available: {exc}")


def test_overview_returns_kpis_trend_and_sites_for_the_primary_scenario_moment() -> None:
    """30 Oct 19:15 is the primary scenario incident: KPI cards show one open incident."""
    response = client.get("/api/overview", params={"as_of": "2026-10-30T19:15:00"})

    assert response.status_code == 200
    body = response.json()
    assert body["kpis"]["open_incidents"] >= 1
    assert body["sites"]
    assert body["trend"]
    assert len(body["history"]["open_incidents_sparkline"]) == 7
    assert body["history"]["open_incidents_sparkline"][-1] == body["kpis"]["open_incidents"]


def test_incidents_lists_the_primary_scenario_candidate_incident() -> None:
    """30 Oct 19:15 clusters into a critical R3 candidate incident."""
    response = client.get("/api/incidents", params={"as_of": "2026-10-30T19:15:00"})

    assert response.status_code == 200
    body = response.json()
    assert any(i["ring_id"] == "R3" and i["severity"] == "critical" for i in body["incidents"])
