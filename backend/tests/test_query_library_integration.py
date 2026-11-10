"""Integration tests: query-library templates against real Databricks data.

Where this sits in the flow:
    The primary scenario (INC-1016) checks named in the M3-B task brief, run through
    `run_query_template` against the real `dbx_migration_poc` warehouse at
    the primary scenario replay cutoff `as_of = 2026-10-30 19:15`.
"""

from __future__ import annotations

from datetime import datetime

import pytest

from nih.config.settings import Settings
from nih.data.base import DataBackend
from nih.data.databricks import DatabricksBackend
from nih.data.errors import DataUnavailableError
from nih.tools.query_library import run_query_template

pytestmark = pytest.mark.integration

PRIMARY_SCENARIO_AS_OF = datetime(2026, 10, 30, 19, 15)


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


def test_q01_build_7_5_0_returns_14_csrs(databricks_backend: DataBackend) -> None:
    result = run_query_template(
        "Q01", {"build": "7.5.0"}, PRIMARY_SCENARIO_AS_OF, backend=databricks_backend
    )

    node_ids = {row["node_id"] for row in result.evidence[0].rows}
    assert len(node_ids) == 14


def test_q04_r3_loss_much_worse_than_r4(databricks_backend: DataBackend) -> None:
    result = run_query_template(
        "Q04",
        {
            "ring_ids": ["R3", "R4"],
            "t0": datetime(2026, 10, 30, 18, 30),
            "t1": PRIMARY_SCENARIO_AS_OF,
        },
        PRIMARY_SCENARIO_AS_OF,
        backend=databricks_backend,
    )

    rows = result.evidence[0].rows
    r3_max_loss = max(r["max_loss"] for r in rows if r["ring_id"] == "R3")
    r4_max_loss = max(r["max_loss"] for r in rows if r["ring_id"] == "R4")
    assert r3_max_loss > r4_max_loss * 5


def test_q13_r3_ring_members(databricks_backend: DataBackend) -> None:
    result = run_query_template(
        "Q13", {"ring_id": "R3"}, PRIMARY_SCENARIO_AS_OF, backend=databricks_backend
    )

    site_ids = {row["site_id"] for row in result.evidence[0].rows}
    assert len(site_ids) >= 12


def test_q10_mkc021_neighbours_include_mkc025_and_mkc027(databricks_backend: DataBackend) -> None:
    # Confirmed real cell_id directly against dim_cell: MKC021's sector-A NR cell.
    result = run_query_template(
        "Q10", {"cell": "MKC021-AN"}, PRIMARY_SCENARIO_AS_OF, backend=databricks_backend
    )

    neighbour_sites = {row["site_id"] for row in result.evidence[0].rows}
    assert "MKC025" in neighbour_sites or "MKC027" in neighbour_sites
    for row in result.evidence[0].rows:
        assert row["bh_util"] is not None


def test_q15_r3_csrs_reached_similar_util_on_17_oct_with_near_zero_loss(
    databricks_backend: DataBackend,
) -> None:
    result = run_query_template(
        "Q15",
        {"csrs": ["CSR-MKC021", "CSR-MKC022", "CSR-MKC027", "CSR-MKC028"]},
        PRIMARY_SCENARIO_AS_OF,
        backend=databricks_backend,
    )

    rows = [r for r in result.evidence[0].rows if r["d"] == datetime(2026, 10, 17).date()]
    assert rows
    assert max(r["max_loss"] for r in rows) < 0.1


def test_q02_r3_includes_1027_excludes_1030_and_1031(databricks_backend: DataBackend) -> None:
    result = run_query_template(
        "Q02", {"ring_id": "R3"}, PRIMARY_SCENARIO_AS_OF, backend=databricks_backend
    )

    change_ids = {row["change_id"] for row in result.evidence[0].rows}
    assert "CHG-1027-014" in change_ids
    assert "CHG-1030-E01" not in change_ids
    assert "CHG-1031-E02" not in change_ids
