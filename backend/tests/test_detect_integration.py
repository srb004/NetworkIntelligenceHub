"""Integration tests: anomaly detection against real Databricks data.

Where this sits in the flow:
    The 6 named scenarios from the M3-B task brief, run against the real
    `dbx_migration_poc` warehouse.
"""

from __future__ import annotations

from datetime import datetime

import pytest

from nih.config.settings import Settings
from nih.data.base import DataBackend
from nih.data.databricks import DatabricksBackend
from nih.data.errors import DataUnavailableError
from nih.tools.detect import detect_anomalies, group_incidents

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def databricks_backend() -> DatabricksBackend:
    """A real Databricks connection via the CD_Cluster OAuth profile."""
    settings = Settings(_env_file=None, data_backend="databricks", query_cache_enabled=False)
    backend = DatabricksBackend(settings)
    try:
        backend.query("SELECT 1")
    except DataUnavailableError as exc:
        pytest.skip(f"Databricks not reachable (CD_Cluster profile not logged in?): {exc}")
    yield backend
    backend.close()


def test_primary_scenario_incident_clustered_on_r3_venue_sites(
    databricks_backend: DataBackend,
) -> None:
    """19:15 on 30 Oct: a critical candidate incident on R3, covering the venue sites."""
    as_of = datetime(2026, 10, 30, 19, 15)

    anomalies = detect_anomalies(as_of, backend=databricks_backend)
    incidents, _informational = group_incidents(anomalies, as_of, backend=databricks_backend)

    r3 = next(i for i in incidents if i.ring_id == "R3")
    assert r3.severity == "critical"
    assert {"MKC021", "MKC022", "MKC027", "MKC028"} <= set(r3.site_ids)


def test_17_oct_high_load_is_informational_not_an_incident(databricks_backend: DataBackend) -> None:
    """21:00 on 17 Oct: the venue rings show high PRB but no fault -- informational only."""
    as_of = datetime(2026, 10, 17, 21, 0)

    anomalies = detect_anomalies(as_of, backend=databricks_backend)
    incidents, informational = group_incidents(anomalies, as_of, backend=databricks_backend)

    venue_incidents = [i for i in incidents if i.ring_id in ("R3", "R4")]
    assert venue_incidents == []
    informational_rings = {item["ring_id"] for item in informational}
    assert {"R3", "R4"} <= informational_rings


def test_9_oct_sleeping_cell_mkc038(databricks_backend: DataBackend) -> None:
    """09:00 on 9 Oct: MKC038-CL is detected as a sleeping cell."""
    as_of = datetime(2026, 10, 9, 9, 0)

    anomalies = detect_anomalies(as_of, backend=databricks_backend)
    sleeping = [a for a in anomalies if a.signal == "sleeping_cell_volume_ratio"]

    assert any(a.entity_id == "MKC038-CL" for a in sleeping)


def test_6_oct_mkc048_050_transport_outage(databricks_backend: DataBackend) -> None:
    """11:00 on 6 Oct: a critical incident on R5 covering MKC048/049/050."""
    as_of = datetime(2026, 10, 6, 11, 0)

    anomalies = detect_anomalies(as_of, backend=databricks_backend)
    incidents, _informational = group_incidents(anomalies, as_of, backend=databricks_backend)

    r5 = next(i for i in incidents if i.ring_id == "R5")
    assert r5.severity == "critical"
    assert {"MKC048", "MKC049", "MKC050"} <= set(r5.site_ids)


def test_13_oct_northgate_ho_success_drop(databricks_backend: DataBackend) -> None:
    """08:00 on 13 Oct: an incident on R1 covering the Northgate sites, HO success symptom."""
    as_of = datetime(2026, 10, 13, 8, 0)

    anomalies = detect_anomalies(as_of, backend=databricks_backend)
    incidents, _informational = group_incidents(anomalies, as_of, backend=databricks_backend)

    r1 = next(i for i in incidents if i.ring_id == "R1")
    assert "ho_sr_pct" in r1.top_symptoms
    assert {"MKC001", "MKC002", "MKC003", "MKC004", "MKC005"} <= set(r1.site_ids)


def test_4_oct_mkc006_cells_out_of_service(databricks_backend: DataBackend) -> None:
    """17:00 on 4 Oct: a critical incident covering MKC006 (cells out of service)."""
    as_of = datetime(2026, 10, 4, 17, 0)

    anomalies = detect_anomalies(as_of, backend=databricks_backend)
    incidents, _informational = group_incidents(anomalies, as_of, backend=databricks_backend)

    mkc006_incident = next(i for i in incidents if "MKC006" in i.site_ids)
    assert mkc006_incident.severity == "critical"
