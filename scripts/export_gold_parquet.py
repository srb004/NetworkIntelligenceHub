"""Export every nih_gold/nih_silver/nih_reference table to local parquet.

Where this sits in the flow:
    Databricks SQL warehouse (nih.data.databricks.DatabricksBackend) ->
    [this script] -> data/parquet/<schema_short>/<table>.parquet ->
    nih.data.duckdb_backend.DuckDBBackend (offline fallback / tests).

What it does:
    Reads `nih.data.tables.TABLE_MAP` -- the exact same logical-name -> table
    map the backend package itself queries through, so this export can never
    drift from what the tools actually read -- and writes each table's full
    (un-as_of-filtered) contents to a parquet file, via `just export-parquet`.

Key domain notes:
    - `inventory_transport_nodes` is exported with an explicit column list
      excluding `sw_build_end_of_period` -- the end-of-period leakage trap
      documented in docs/data_dictionary_gold.md -- so it is physically
      absent from the offline parquet file too, not just query-time-guarded.
    - Full overwrite every run (these are small, rebuilt-from-scratch demo
      tables): writes to a `.tmp` path then `os.replace()`s into place, so an
      interrupted run never leaves a half-written file behind.
    - Exports full table contents, not as_of-filtered -- `nih.tools.asof`
      applies every leakage rule at query time against these same parquet
      views, exactly as it would against the live Databricks tables.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import time
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import duckdb

from nih.config.logging import setup_logging
from nih.config.settings import Settings, get_settings
from nih.data.base import DataBackend
from nih.data.databricks import DatabricksBackend
from nih.data.tables import TABLE_MAP, TableRef

logger = logging.getLogger(__name__)

# The leakage trap: this is the only column deliberately excluded from an
# otherwise `SELECT *`-shaped export (docs/data_dictionary_gold.md).
_TRANSPORT_NODE_SAFE_COLUMNS = ("node_id", "node_type", "site_id", "ring_id", "vendor", "model")


@dataclass(frozen=True)
class ExportPlan:
    """What to export for one logical table."""

    logical_name: str
    ref: TableRef
    select_sql: str


def _build_export_plans(logical_names: Iterable[str]) -> list[ExportPlan]:
    """Resolve each requested logical name to a `ExportPlan`.

    Args:
        logical_names: Logical table names from `nih.data.tables.TABLE_MAP`.

    Returns:
        One `ExportPlan` per name, in the given order.

    Raises:
        KeyError: If a name isn't in `TABLE_MAP` (which never contains
            `nih_eval` -- see `nih.data.tables`).
    """
    plans = []
    for name in logical_names:
        ref = TABLE_MAP[name]
        if name == "inventory_transport_nodes":
            select_sql = f"SELECT {', '.join(_TRANSPORT_NODE_SAFE_COLUMNS)}"
        else:
            select_sql = "SELECT *"
        plans.append(ExportPlan(logical_name=name, ref=ref, select_sql=select_sql))
    return plans


def _export_one(
    backend: DataBackend, plan: ExportPlan, out_dir: Path, *, dry_run: bool
) -> tuple[str, int]:
    """Fetch and write one table's parquet file.

    Args:
        backend: Connected backend to query (a `DatabricksBackend` in
            production; any `DataBackend` works, which is what makes this
            function unit-testable without a real connection).
        plan: What/how to export.
        out_dir: Root output directory.
        dry_run: If true, only report the row count -- write nothing.

    Returns:
        `(logical_name, row_count)`.
    """
    sql = f"{plan.select_sql} FROM {backend.table(plan.logical_name)}"
    df = backend.query(sql)

    schema_short = plan.ref.schema.removeprefix("nih_")
    target_dir = out_dir / schema_short
    target_path = target_dir / f"{plan.ref.table}.parquet"

    if dry_run:
        logger.info(
            "dry-run: would export %s -> %s (%d rows)", plan.logical_name, target_path, len(df)
        )
        return plan.logical_name, len(df)

    target_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_suffix(".parquet.tmp")

    # DuckDB's own parquet writer is used here (not `df.to_parquet`) so this
    # script needs no new `pyarrow` dependency -- see the M3-A plan.
    con = duckdb.connect(":memory:")
    try:
        con.register("frame", df)
        con.execute(f"COPY (SELECT * FROM frame) TO '{tmp_path.as_posix()}' (FORMAT PARQUET)")
    finally:
        con.close()
    os.replace(tmp_path, target_path)

    logger.info("exported %s -> %s (%d rows)", plan.logical_name, target_path, len(df))
    return plan.logical_name, len(df)


def export_gold_parquet(
    *,
    settings: Settings | None = None,
    catalog: str | None = None,
    table_names: Iterable[str] | None = None,
    out_dir: Path | None = None,
    dry_run: bool = False,
) -> dict[str, int]:
    """Export the requested tables and write a `_manifest.json`.

    Args:
        settings: Application settings. Defaults to `get_settings()`.
        catalog: Override the catalog to export from. Defaults to
            `settings.databricks_catalog`.
        table_names: Logical table names to export. Defaults to every name
            in `nih.data.tables.TABLE_MAP`.
        out_dir: Root output directory. Defaults to `settings.parquet_dir`.
        dry_run: If true, report row counts without writing any files.

    Returns:
        A mapping of logical table name -> row count exported.
    """
    settings = settings or get_settings()
    if catalog is not None:
        settings = settings.model_copy(update={"databricks_catalog": catalog})

    out_dir = out_dir or settings.parquet_dir
    plans = _build_export_plans(table_names or sorted(TABLE_MAP))

    backend = DatabricksBackend(settings)
    row_counts: dict[str, int] = {}
    try:
        for plan in plans:
            start = time.monotonic()
            name, row_count = _export_one(backend, plan, out_dir, dry_run=dry_run)
            row_counts[name] = row_count
            logger.debug("export of %s took %.1fms", name, (time.monotonic() - start) * 1000)
    finally:
        backend.close()

    if not dry_run:
        manifest = {
            name: {"row_count": count, "exported_at_utc": datetime.now(UTC).isoformat()}
            for name, count in row_counts.items()
        }
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "_manifest.json").write_text(json.dumps(manifest, indent=2))

    return row_counts


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", default=None, help="Override the Unity Catalog catalog name.")
    parser.add_argument(
        "--tables",
        default=None,
        help="Comma-separated logical table names to export (default: all).",
    )
    parser.add_argument(
        "--out-dir", default=None, help="Output directory (default: settings.parquet_dir)."
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Report row counts without writing files."
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    """CLI entrypoint: `uv run python scripts/export_gold_parquet.py [...]`."""
    args = _parse_args(argv)
    setup_logging(get_settings().log_level)

    table_names = args.tables.split(",") if args.tables else None
    out_dir = Path(args.out_dir) if args.out_dir else None

    row_counts = export_gold_parquet(
        catalog=args.catalog, table_names=table_names, out_dir=out_dir, dry_run=args.dry_run
    )
    total = sum(row_counts.values())
    logger.info("export complete: %d table(s), %d total row(s)", len(row_counts), total)


if __name__ == "__main__":
    main()
