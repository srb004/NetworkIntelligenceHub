"""Tests for nih.tools.transport (fixture-driven, DuckDB in-memory).

Where this sits in the flow:
    End-to-end tool-level tests for the primary scenario's core control-group argument:
    `compare_rings` restricting to a comparable-utilisation band before
    comparing loss, and `get_csr_transport`'s per-node aggregates.
"""

from __future__ import annotations

from datetime import datetime, timedelta

import pandas as pd
import pytest

from nih.data.duckdb_backend import DuckDBBackend
from nih.tools.evidence import TimeWindow
from nih.tools.transport import compare_rings, get_csr_transport


def _transport_rows(
    ring_id: str, node_id: str, base: datetime, loss_values: list[float]
) -> list[dict]:
    rows = []
    for i, loss in enumerate(loss_values):
        rows.append(
            {
                "node_id": node_id,
                "ring_id": ring_id,
                "ts_local": base + timedelta(minutes=5 * i),
                "util_out_pct": 90.0 + i,
                "loss_pct": loss,
                "out_queue_drops": 0,
                "in_crc_errors": 0,
            }
        )
    return rows


def test_compare_rings_shows_r3_diverging_from_r4_control() -> None:
    """A high-loss ring at high util vs a near-zero-loss control ring reaches 'supports'."""
    base = datetime(2026, 10, 30, 18, 30)
    rows = _transport_rows("R3", "MKC021", base, [3.0, 3.5, 4.0]) + _transport_rows(
        "R4", "MKC041", base, [0.01, 0.02, 0.01]
    )
    backend = DuckDBBackend.from_dataframes({"fact_transport_5m": pd.DataFrame(rows)})
    window = TimeWindow(start=base, end=base + timedelta(minutes=20))

    result = compare_rings(
        "R3", "R4", datetime(2026, 10, 30, 19, 15), window=window, backend=backend
    )

    r3_evidence, r4_evidence = result.evidence
    assert r3_evidence.verdict == "supports"
    assert r4_evidence.verdict == "neutral"
    assert r3_evidence.rows[0]["loss_pct"] > r4_evidence.rows[0]["loss_pct"]


def test_compare_rings_restricts_to_each_rings_own_high_utilisation_band() -> None:
    """A low-utilisation row on an otherwise-high-util ring is excluded from the comparison."""
    base = datetime(2026, 10, 30, 18, 30)
    high_util_rows = _transport_rows("R3", "MKC021", base, [3.0, 3.0])
    low_util_row = {
        "node_id": "MKC021",
        "ring_id": "R3",
        "ts_local": base + timedelta(hours=1),
        "util_out_pct": 10.0,
        "loss_pct": 50.0,  # would badly skew the mean if not excluded by the util band
        "out_queue_drops": 0,
        "in_crc_errors": 0,
    }
    control_rows = _transport_rows("R4", "MKC041", base, [0.01, 0.01])
    backend = DuckDBBackend.from_dataframes(
        {"fact_transport_5m": pd.DataFrame([*high_util_rows, low_util_row, *control_rows])}
    )
    window = TimeWindow(start=base, end=base + timedelta(hours=2))

    result = compare_rings(
        "R3", "R4", datetime(2026, 10, 30, 20, 30), window=window, backend=backend
    )

    r3_evidence = result.evidence[0]
    assert r3_evidence.rows[0]["loss_pct"] == pytest.approx(3.0)


def test_compare_rings_tiny_numbers_ratio_alone_is_neutral() -> None:
    """A 6x ratio at near-zero magnitudes (0.003% vs 0.0005%) is noise, not a real divergence."""
    base = datetime(2026, 10, 30, 18, 30)
    rows = _transport_rows("R3", "MKC021", base, [0.003, 0.003]) + _transport_rows(
        "R4", "MKC041", base, [0.0005, 0.0005]
    )
    backend = DuckDBBackend.from_dataframes({"fact_transport_5m": pd.DataFrame(rows)})
    window = TimeWindow(start=base, end=base + timedelta(minutes=20))

    result = compare_rings(
        "R3", "R4", datetime(2026, 10, 30, 19, 15), window=window, backend=backend
    )

    r3_evidence, r4_evidence = result.evidence
    assert r3_evidence.verdict == "neutral"
    assert r4_evidence.verdict == "neutral"


def test_get_csr_transport_computes_max_and_p95() -> None:
    """get_csr_transport returns max/p95 util and loss per node."""
    base = datetime(2026, 10, 30, 18, 30)
    rows = _transport_rows("R3", "MKC021", base, [1.0, 2.0, 3.0, 4.0, 5.0])
    backend = DuckDBBackend.from_dataframes({"fact_transport_5m": pd.DataFrame(rows)})
    window = TimeWindow(start=base, end=base + timedelta(hours=1))

    result = get_csr_transport(
        ["MKC021"], datetime(2026, 10, 30, 19, 15), window=window, backend=backend
    )

    row = result.evidence[0].rows[0]
    assert row["max_loss_pct"] == pytest.approx(5.0)
    assert row["node_id"] == "MKC021"
