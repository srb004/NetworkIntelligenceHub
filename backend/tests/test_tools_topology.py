"""Tests for nih.tools.topology (fixture-driven, DuckDB in-memory).

Where this sits in the flow:
    End-to-end tool-level tests for ring membership enrichment and the
    ACT-STEER-01 precondition check (`get_neighbors_with_headroom`).
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import pytest

from nih.data.duckdb_backend import DuckDBBackend
from nih.tools.topology import get_neighbors_with_headroom, get_ring_members

_DIM_SITE = pd.DataFrame(
    [
        {
            "site_id": "MKC021",
            "site_name": "Riverside East 1",
            "ring_id": "R3",
            "csr_id": "CSR-MKC021",
            "weather_zone": "Z-CENTRAL",
            "power_backup": "battery",
            "structure_type": "rooftop",
            "site_class": "venue",
        },
        {
            "site_id": "MKC025",
            "site_name": "Riverside East 5",
            "ring_id": "R3",
            "csr_id": "CSR-MKC025",
            "weather_zone": "Z-CENTRAL",
            "power_backup": "battery",
            "structure_type": "rooftop",
            "site_class": "venue",
        },
    ]
)

_SW_HISTORY = pd.DataFrame(
    [
        {
            "node_id": "CSR-MKC021",
            "sw_build": "7.5.0",
            "change_id": "CHG-1027-014",
            "effective_from_local": datetime(2026, 10, 27, 2, 0),
            "effective_to_local": None,
        },
        {
            "node_id": "CSR-MKC025",
            "sw_build": "7.5.0",
            "change_id": "CHG-1027-014",
            "effective_from_local": datetime(2026, 10, 27, 2, 0),
            "effective_to_local": None,
        },
    ]
)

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
            "node_id": "CSR-MKC025",
            "node_type": "CSR",
            "site_id": "MKC025",
            "ring_id": "R3",
            "vendor": "V",
            "model": "M",
        },
    ]
)


def test_get_ring_members_enriches_each_site_with_current_sw_build() -> None:
    """Every member site is listed with its CSR's as_of-correct software build."""
    backend = DuckDBBackend.from_dataframes(
        {
            "dim_site": _DIM_SITE,
            "inventory_sw_history": _SW_HISTORY,
            "inventory_transport_nodes": _NODES,
        }
    )

    result = get_ring_members("R3", datetime(2026, 10, 30, 19, 15), backend=backend)

    rows = result.evidence[0].rows
    assert {r["site_id"] for r in rows} == {"MKC021", "MKC025"}
    assert all(r["csr_sw_build"] == "7.5.0" for r in rows)


def test_get_neighbors_with_headroom_requires_exactly_one_scope() -> None:
    """Passing both or neither of cell_id/site_id is a caller error."""
    backend = DuckDBBackend.from_dataframes(
        {"inventory_cell_neighbors": pd.DataFrame({"source_cell_id": []})}
    )

    with pytest.raises(ValueError, match="exactly one"):
        get_neighbors_with_headroom(datetime(2026, 10, 30, 19, 15), backend=backend)


def test_get_neighbors_with_headroom_flags_no_headroom_when_shared_ring_is_loaded() -> None:
    """Reproduces the primary scenario's steering-rejected story: same-ring neighbours
    have no headroom."""
    neighbors = pd.DataFrame([{"source_cell_id": "C-MKC021-A", "target_cell_id": "C-MKC025-A"}])
    cells = pd.DataFrame([{"cell_id": "C-MKC025-A", "site_id": "MKC025"}])
    pm = pd.DataFrame(
        [
            {
                "cell_id": "C-MKC025-A",
                "site_id": "MKC025",
                "ts_local": datetime(2026, 10, 30, 19, 0),
                "prb_util_dl_pct": 95.0,
                "file_received_ts_local": datetime(2026, 10, 30, 19, 0),
            }
        ]
    )
    transport = pd.DataFrame(
        [
            {
                "node_id": "CSR-MKC025",
                "ring_id": "R3",
                "ts_local": datetime(2026, 10, 30, 19, 0),
                "util_out_pct": 92.0,
                "loss_pct": 3.0,
            }
        ]
    )
    alarms = pd.DataFrame(
        [
            {
                "ne_id": "CSR-MKC025",
                "received_time_utc": datetime(2026, 10, 30, 22, 0),
                "cleared_time_utc": None,
            }
        ]
    )
    backend = DuckDBBackend.from_dataframes(
        {
            "inventory_cell_neighbors": neighbors,
            "dim_cell": cells,
            "dim_site": _DIM_SITE,
            "pm_cell_15min": pm,
            "fact_transport_5m": transport,
            "fact_alarms": alarms,
        }
    )

    result = get_neighbors_with_headroom(
        datetime(2026, 10, 30, 19, 15), cell_id="C-MKC021-A", backend=backend
    )

    row = result.evidence[0].rows[0]
    assert row["has_headroom"] is False
    assert row["open_transport_alarm"] is True
    assert result.evidence[0].verdict == "supports"
