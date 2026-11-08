"""Tests for scripts/export_gold_parquet.py (unit, no real Databricks connection).

Where this sits in the flow:
    Verifies the export script's table-selection and column-safety logic
    using a fake `DataBackend`, independent of any real connection.

What it does:
    Checks that the resolved export plan never includes an eval-schema
    table, that `inventory_transport_nodes` is never exported with its
    leakage-trap column, and that re-running an export is idempotent
    (same row counts, no duplication).
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import pytest
from export_gold_parquet import _build_export_plans, _export_one


class _StubBackend:
    """A fake `DataBackend` returning a fixed frame for any query."""

    def __init__(self, frame: pd.DataFrame) -> None:
        self._frame = frame
        self.queries: list[str] = []

    def query(self, sql: str, params: Mapping[str, Any] | None = None) -> pd.DataFrame:
        self.queries.append(sql)
        return self._frame.copy()

    def table(self, logical_name: str) -> str:
        return logical_name

    def close(self) -> None:
        pass


def test_build_export_plans_never_includes_eval_schema() -> None:
    """No plan may target the eval answer-key schema."""
    plans = _build_export_plans(["dim_site", "fact_alarms", "inventory_sw_history"])

    assert all(plan.ref.schema != "nih_eval" for plan in plans)


def test_inventory_transport_nodes_plan_excludes_leakage_column() -> None:
    """The generated SELECT for inventory_transport_nodes never includes sw_build_end_of_period."""
    (plan,) = _build_export_plans(["inventory_transport_nodes"])

    assert "sw_build_end_of_period" not in plan.select_sql
    assert "node_id" in plan.select_sql


def test_other_tables_use_select_star() -> None:
    """Any table besides inventory_transport_nodes is exported with a plain SELECT *."""
    (plan,) = _build_export_plans(["dim_site"])

    assert plan.select_sql == "SELECT *"


def test_export_one_writes_a_parquet_file_and_is_idempotent(tmp_path: Path) -> None:
    """Running the same export twice produces the same row count, not a duplicate."""
    frame = pd.DataFrame({"site_id": ["MKC021", "MKC022"]})
    backend = _StubBackend(frame)
    (plan,) = _build_export_plans(["dim_site"])

    name_1, count_1 = _export_one(backend, plan, tmp_path, dry_run=False)
    name_2, count_2 = _export_one(backend, plan, tmp_path, dry_run=False)

    assert name_1 == name_2 == "dim_site"
    assert count_1 == count_2 == 2

    con = duckdb.connect(":memory:")
    try:
        written = con.execute(
            f"SELECT * FROM read_parquet('{(tmp_path / 'gold' / 'dim_site.parquet').as_posix()}')"
        ).fetchdf()
    finally:
        con.close()
    assert len(written) == 2


def test_export_one_dry_run_writes_nothing(tmp_path: Path) -> None:
    """--dry-run reports the row count without touching disk."""
    backend = _StubBackend(pd.DataFrame({"site_id": ["MKC021"]}))
    (plan,) = _build_export_plans(["dim_site"])

    _, count = _export_one(backend, plan, tmp_path, dry_run=True)

    assert count == 1
    assert not (tmp_path / "gold" / "dim_site.parquet").exists()


def test_build_export_plans_rejects_unknown_table() -> None:
    """A typo'd logical name fails loudly, not silently."""
    with pytest.raises(KeyError):
        _build_export_plans(["not_a_real_table"])
