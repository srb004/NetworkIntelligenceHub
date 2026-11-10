"""Integration tests: action-precondition checks against real Databricks data.

Where this sits in the flow:
    The three named scenarios from the M3-B task brief -- this is the
    demo's core safety story: code must reject unsafe steering, not an
    LLM's opinion.
"""

from __future__ import annotations

from datetime import datetime

import pytest

from nih.config.settings import Settings
from nih.data.base import DataBackend
from nih.data.databricks import DatabricksBackend
from nih.data.errors import DataUnavailableError
from nih.tools.actions import ActionTargets, check_action

pytestmark = pytest.mark.integration

PRIMARY_SCENARIO_AS_OF = datetime(2026, 10, 30, 19, 15)
R3_CSRS = [f"CSR-MKC0{n}" for n in range(21, 33)]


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


def test_rs02_steering_not_eligible_with_ring_build_info(databricks_backend: DataBackend) -> None:
    """RS-02 (21:15): steering from MKC021 to MKC025/MKC027 fails preconditions."""
    targets = ActionTargets(cell_ids=["MKC025-AN", "MKC027-AN"], source_cell_id="MKC021-AN")

    result = check_action(
        "ACT-STEER-01", targets, datetime(2026, 10, 30, 21, 15), backend=databricks_backend
    )

    assert result.eligible is False
    failed_names = {c.name for c in result.failed_checks}
    assert "target_sites_backhaul_below_threshold" in failed_names or (
        "no_open_transport_alarms_on_target_csrs" in failed_names
    )
    assert any("shares ring: True" in note and "shares build: True" in note for note in result.info)


def test_primary_scenario_csr_rb_01_eligible_with_peak_hour_warning(
    databricks_backend: DataBackend,
) -> None:
    """At the primary scenario as_of, rolling back the 12 R3 CSRs is eligible, with a
    peak-hour warning."""
    targets = ActionTargets(node_ids=R3_CSRS)

    result = check_action(
        "ACT-CSR-RB-01", targets, PRIMARY_SCENARIO_AS_OF, backend=databricks_backend
    )

    assert result.eligible is True
    assert result.approval_required == "Transport engineer sign-off + emergency CAB"
    assert any("busy hour" in w for w in result.warnings)


def test_primary_scenario_csr_qos_01_eligible(databricks_backend: DataBackend) -> None:
    """At the primary scenario as_of, the vendor workaround is eligible (all R3 CSRs on 7.5.0)."""
    targets = ActionTargets(node_ids=R3_CSRS)

    result = check_action(
        "ACT-CSR-QOS-01", targets, PRIMARY_SCENARIO_AS_OF, backend=databricks_backend
    )

    assert result.eligible is True


def test_lookalike_inc1007_csr_rb_01_not_eligible_on_r5(databricks_backend: DataBackend) -> None:
    """INC-1007 (14 Oct 18:30): R5 CSRs never upgraded -- no previous build to roll back to."""
    r5_csrs = databricks_backend.query(
        f"SELECT csr_id FROM {databricks_backend.table('dim_site')} WHERE ring_id = 'R5'"
    )["csr_id"].tolist()
    targets = ActionTargets(node_ids=r5_csrs)

    result = check_action(
        "ACT-CSR-RB-01", targets, datetime(2026, 10, 14, 18, 30), backend=databricks_backend
    )

    assert result.eligible is False
    assert any(
        c.name == "previous_build_on_standby_partition" and not c.passed
        for c in result.failed_checks
    )


def test_lookalike_inc1007_prov_tkt_01_eligible_on_agg_r5_uplink(
    databricks_backend: DataBackend,
) -> None:
    """INC-1007: the AGG-R5 uplink is a leased circuit -- ACT-PROV-TKT-01 is eligible."""
    targets = ActionTargets(link_ids=["LNK-AGG-R5-UP"])

    result = check_action(
        "ACT-PROV-TKT-01", targets, datetime(2026, 10, 14, 18, 30), backend=databricks_backend
    )

    assert result.eligible is True
