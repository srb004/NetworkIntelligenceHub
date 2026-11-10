"""Tests for nih.tools.changes (fixture-driven, DuckDB in-memory).

Where this sits in the flow:
    End-to-end tool-level tests for the portable `fn_csr_sw_asof`
    reimplementation (`get_sw_footprint`/`get_sw_state`) and
    `get_recent_changes`'s primary scenario inclusion/exclusion behaviour.
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd

from nih.data.duckdb_backend import DuckDBBackend
from nih.tools.changes import get_recent_changes, get_sw_footprint, get_sw_state

_NODES = pd.DataFrame(
    [
        {
            "node_id": "CSR-MKC021",
            "node_type": "CSR",
            "site_id": "MKC021",
            "ring_id": "R3",
            "vendor": "V",
            "model": "M",
        },
        {
            "node_id": "CSR-MKC041",
            "node_type": "CSR",
            "site_id": "MKC041",
            "ring_id": "R4",
            "vendor": "V",
            "model": "M",
        },
    ]
)

_SW_HISTORY = pd.DataFrame(
    [
        {
            "node_id": "CSR-MKC021",
            "sw_build": "7.4.2",
            "change_id": None,
            "effective_from_local": datetime(2026, 1, 1),
            "effective_to_local": datetime(2026, 10, 27, 2, 0),
        },
        {
            "node_id": "CSR-MKC021",
            "sw_build": "7.5.0",
            "change_id": "CHG-1027-014",
            "effective_from_local": datetime(2026, 10, 27, 2, 0),
            "effective_to_local": datetime(2026, 10, 31, 3, 0),
        },
        {
            "node_id": "CSR-MKC021",
            "sw_build": "7.4.2",
            "change_id": "CHG-1031-E02",
            "effective_from_local": datetime(2026, 10, 31, 3, 0),
            "effective_to_local": None,
        },
        {
            "node_id": "CSR-MKC041",
            "sw_build": "7.4.2",
            "change_id": None,
            "effective_from_local": datetime(2026, 1, 1),
            "effective_to_local": None,
        },
    ]
)


def _backend() -> DuckDBBackend:
    return DuckDBBackend.from_dataframes(
        {"inventory_sw_history": _SW_HISTORY, "inventory_transport_nodes": _NODES}
    )


def test_get_sw_footprint_matches_build_and_as_of() -> None:
    """Only the CSR currently on the requested build at as_of is returned."""
    result = get_sw_footprint("7.5.0", datetime(2026, 10, 30, 19, 15), backend=_backend())

    rows = result.evidence[0].rows
    assert [r["node_id"] for r in rows] == ["CSR-MKC021"]


def test_get_sw_footprint_excludes_never_leaks_end_of_period_column() -> None:
    """The returned columns never include sw_build_end_of_period."""
    result = get_sw_footprint("7.5.0", datetime(2026, 10, 30, 19, 15), backend=_backend())

    assert "sw_build_end_of_period" not in result.evidence[0].columns


def test_get_sw_state_single_node_lookup_both_directions() -> None:
    """Rollout visible at the primary scenario as_of; rollback visible after the fact."""
    backend = _backend()

    before = get_sw_state(["CSR-MKC021"], datetime(2026, 10, 30, 19, 15), backend=backend)
    assert before.evidence[0].rows[0]["sw_build"] == "7.5.0"

    after = get_sw_state(["CSR-MKC021"], datetime(2026, 10, 31, 4, 0), backend=backend)
    assert after.evidence[0].rows[0]["sw_build"] == "7.4.2"


_CHANGES = pd.DataFrame(
    [
        {
            "change_id": "CHG-1027-014",
            "target_type": "CSR",
            "target_id": "CSR-MKC021",
            "site_id": "MKC021",
            "ring_id": "R3",
            "change_type": "software",
            "domain": "Transport",
            "summary": "CSR-OS 7.5.0 rollout",
            "risk": 2,
            "status": "Completed",
            "implementer_group": "transport-eng",
            "mop_doc_id": "KV-003",
            "rollback_plan": "revert to 7.4.2",
            "planned_start_local": datetime(2026, 10, 27, 1, 0),
            "planned_end_local": datetime(2026, 10, 27, 3, 0),
            "actual_start_local": datetime(2026, 10, 27, 2, 0),
            "actual_end_local": datetime(2026, 10, 27, 2, 45),
        },
        {
            "change_id": "CHG-1030-E01",
            "target_type": "CELL",
            "target_id": "MKC021-cell",
            "site_id": "MKC021",
            "ring_id": "R3",
            "change_type": "config",
            "domain": "RAN",
            "summary": "Emergency steering CIO adjustment",
            "risk": 2,
            "status": "Scheduled",
            "implementer_group": "noc-tier2",
            "mop_doc_id": None,
            "rollback_plan": "remove CIO offsets",
            "planned_start_local": datetime(2026, 10, 30, 21, 20),
            "planned_end_local": datetime(2026, 10, 30, 22, 0),
            "actual_start_local": None,
            "actual_end_local": None,
        },
    ]
)


def test_get_recent_changes_includes_started_excludes_future_planned() -> None:
    """Reproduces the primary scenario rule: CHG-1027-014 included, CHG-1030-E01 excluded."""
    backend = DuckDBBackend.from_dataframes({"fact_changes": _CHANGES})

    result = get_recent_changes(
        datetime(2026, 10, 30, 19, 15), ring_ids=["R3"], lookback_days=7, backend=backend
    )

    change_ids = [r["change_id"] for r in result.evidence[0].rows]
    assert "CHG-1027-014" in change_ids
    assert "CHG-1030-E01" not in change_ids
