"""Tests for nih.tools.actions (fixture-driven, DuckDB in-memory).

Where this sits in the flow:
    Happy/unhappy-path unit tests for each `_check_*` function and
    `check_action`/`rank_actions`'s dispatch, independent of a real
    Databricks connection.
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import pytest

from nih.data.duckdb_backend import DuckDBBackend
from nih.tools.actions import ActionTargets, check_action, rank_actions

AS_OF = datetime(2026, 10, 30, 19, 15)

_ACTION_CATALOG_ROWS = [
    {
        "action_id": "ACT-MONITOR-01",
        "action_name": "Monitor only - no action",
        "domain": "Any",
        "risk_tier": "0",
        "approval_required": "None",
        "blast_radius_limit": "n/a",
        "preconditions": "Expected load or no service impact",
        "verification": "n/a",
        "rollback": "n/a",
        "procedure_doc_id": None,
    },
    {
        "action_id": "ACT-CSR-QOS-01",
        "action_name": "Apply vendor workaround buffer profile SB-HIGHLOAD",
        "domain": "Transport",
        "risk_tier": "3",
        "approval_required": "Transport engineer sign-off + emergency CAB",
        "blast_radius_limit": "<= 12 CSRs",
        "preconditions": "Build 7.5.0; vendor-approved workaround for KI-7712",
        "verification": "Queue drops < 0.05% within 15 min",
        "rollback": "Revert to SB-DEFAULT",
        "procedure_doc_id": "KV-001",
    },
    {
        "action_id": "ACT-PROV-TKT-01",
        "action_name": "Open provider ticket",
        "domain": "Transport",
        "risk_tier": "1",
        "approval_required": "Auto-allowed",
        "blast_radius_limit": "1 circuit",
        "preconditions": "Loss or latency isolated to a leased circuit",
        "verification": "Provider acknowledges",
        "rollback": "n/a",
        "procedure_doc_id": None,
    },
    {
        "action_id": "ACT-GEN-01",
        "action_name": "Dispatch portable generator",
        "domain": "Power",
        "risk_tier": "1",
        "approval_required": "Auto-allowed",
        "blast_radius_limit": "1 site",
        "preconditions": "Mains failure with battery < 2 h remaining",
        "verification": "Site on generator before battery exhaustion",
        "rollback": "n/a",
        "procedure_doc_id": None,
    },
]


def _backend(**extra_tables: pd.DataFrame) -> DuckDBBackend:
    tables = {
        "action_catalog": pd.DataFrame(_ACTION_CATALOG_ROWS),
        **extra_tables,
    }
    return DuckDBBackend.from_dataframes(tables)


def test_monitor_01_is_always_eligible() -> None:
    backend = _backend()

    result = check_action("ACT-MONITOR-01", ActionTargets(), AS_OF, backend=backend)

    assert result.eligible is True
    assert result.checks == []
    assert result.risk_tier == 0


def test_unknown_action_id_raises_keyerror() -> None:
    backend = _backend()

    with pytest.raises(KeyError, match="unknown action_id"):
        check_action("ACT-NOT-REAL", ActionTargets(), AS_OF, backend=backend)


def test_csr_qos_01_eligible_when_all_targets_on_required_build() -> None:
    sw_history = pd.DataFrame(
        [
            {
                "node_id": "CSR-MKC021",
                "sw_build": "7.5.0",
                "change_id": "CHG-1",
                "effective_from_local": datetime(2026, 10, 27, 2, 0),
                "effective_to_local": None,
            }
        ]
    )
    nodes = pd.DataFrame(
        [{"node_id": "CSR-MKC021", "node_type": "CSR", "site_id": "MKC021", "ring_id": "R3"}]
    )
    backend = _backend(inventory_sw_history=sw_history, inventory_transport_nodes=nodes)

    result = check_action(
        "ACT-CSR-QOS-01", ActionTargets(node_ids=["CSR-MKC021"]), AS_OF, backend=backend
    )

    assert result.eligible is True


def test_csr_qos_01_not_eligible_on_wrong_build() -> None:
    sw_history = pd.DataFrame(
        [
            {
                "node_id": "CSR-MKC041",
                "sw_build": "7.4.2",
                "change_id": None,
                "effective_from_local": datetime(2026, 1, 1),
                "effective_to_local": None,
            }
        ]
    )
    nodes = pd.DataFrame(
        [{"node_id": "CSR-MKC041", "node_type": "CSR", "site_id": "MKC041", "ring_id": "R4"}]
    )
    backend = _backend(inventory_sw_history=sw_history, inventory_transport_nodes=nodes)

    result = check_action(
        "ACT-CSR-QOS-01", ActionTargets(node_ids=["CSR-MKC041"]), AS_OF, backend=backend
    )

    assert result.eligible is False
    assert result.failed_checks[0].name == "targets_on_required_build"


def test_prov_tkt_01_eligible_for_leased_circuit() -> None:
    edges = pd.DataFrame(
        [
            {
                "link_id": "LNK-1",
                "circuit_provider": "Acme",
                "a_node": "AGG-R5-01",
                "medium": "leased_ethernet",
            }
        ]
    )
    backend = _backend(topology_edges=edges)

    result = check_action(
        "ACT-PROV-TKT-01", ActionTargets(link_ids=["LNK-1"]), AS_OF, backend=backend
    )

    assert result.eligible is True


def test_prov_tkt_01_not_eligible_without_circuit_provider() -> None:
    edges = pd.DataFrame(
        [{"link_id": "LNK-2", "circuit_provider": None, "a_node": "CSR-MKC021", "medium": "fiber"}]
    )
    backend = _backend(topology_edges=edges)

    result = check_action(
        "ACT-PROV-TKT-01", ActionTargets(link_ids=["LNK-2"]), AS_OF, backend=backend
    )

    assert result.eligible is False


def test_gen_01_eligible_when_on_battery() -> None:
    dim_site = pd.DataFrame([{"site_id": "MKC044", "power_backup": "battery"}])
    alarms = pd.DataFrame(
        [
            {
                "alarm_id": "A1",
                "site_id": "MKC044",
                "ne_type": "SITE_POWER",
                "specific_problem": "Mains failure",
                "perceived_severity": "Major",
                "additional_text": None,
                "event_time_utc": datetime(2026, 10, 30, 22, 0),
                "event_time_local": datetime(2026, 10, 30, 18, 0),
                "received_time_utc": datetime(2026, 10, 30, 22, 5),
                "cleared_time_utc": None,
                "cleared_time_local": None,
            }
        ]
    )
    backend = _backend(dim_site=dim_site, fact_alarms=alarms)

    result = check_action("ACT-GEN-01", ActionTargets(site_ids=["MKC044"]), AS_OF, backend=backend)

    assert result.eligible is True
    assert any("battery-remaining-time" in note for note in result.info)


def test_gen_01_not_eligible_without_power_alarm() -> None:
    dim_site = pd.DataFrame([{"site_id": "MKC044", "power_backup": "battery"}])
    empty_alarms = pd.DataFrame(
        columns=[
            "alarm_id",
            "site_id",
            "ne_type",
            "specific_problem",
            "perceived_severity",
            "additional_text",
            "event_time_utc",
            "event_time_local",
            "received_time_utc",
            "cleared_time_utc",
            "cleared_time_local",
        ]
    )
    backend = _backend(dim_site=dim_site, fact_alarms=empty_alarms)

    result = check_action("ACT-GEN-01", ActionTargets(site_ids=["MKC044"]), AS_OF, backend=backend)

    assert result.eligible is False


def test_rank_actions_orders_eligible_candidates_by_risk_tier() -> None:
    edges = pd.DataFrame(
        [
            {
                "link_id": "LNK-1",
                "circuit_provider": "Acme",
                "a_node": "CSR-MKC043",
                "medium": "leased_ethernet",
            }
        ]
    )
    backend = _backend(topology_edges=edges)

    assessments = rank_actions(
        "Provider circuit degradation", ActionTargets(link_ids=["LNK-1"]), AS_OF, backend=backend
    )

    # Both eligible; ACT-MONITOR-01 (risk_tier 0) sorts ahead of ACT-PROV-TKT-01 (risk_tier 1).
    assert [a.action_id for a in assessments] == ["ACT-MONITOR-01", "ACT-PROV-TKT-01"]
    assert all(a.eligible for a in assessments)


def test_rank_actions_returns_empty_for_unmapped_root_cause() -> None:
    backend = _backend()

    assessments = rank_actions(
        "Some unmapped failure mode", ActionTargets(), AS_OF, backend=backend
    )

    assert assessments == []
