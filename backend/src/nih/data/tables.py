"""Logical table name -> physical Unity Catalog / DuckDB table resolver.

Where this sits in the flow:
    nih.data.{databricks,duckdb_backend} -> [this module] -> every SQL string
    built in nih.tools.*.

What it does:
    Maps a short logical name (e.g. "fact_alarms") used by tool code to its
    physical schema, so tool modules never hardcode "nih_gold"/"nih_silver"
    strings. This is the single place that decides which tables exist and
    which schema they live in.

Key domain notes:
    - The answer-key schema (see CLAUDE.md hard rule 2: agents/tools may
      never read it) is never, and must never be, an entry in any of the
      maps below. This is enforced by `tests/test_data_tables.py`, which
      scans both the resolved dict values AND this module's own source text
      for that schema's literal name (deliberately not spelled out in this
      docstring, so the source-text scan stays a meaningful check).
    - `inventory_transport_nodes` is included only for its non-leaking
      columns (`node_id, node_type, site_id, ring_id, vendor, model`). Every
      caller that joins against it (nih.tools.changes._csr_sw_asof_rows,
      scripts/export_gold_parquet.py) must select columns explicitly and must
      never `SELECT *` on it -- `sw_build_end_of_period` is the end-of-period
      leakage trap documented in docs/data_dictionary_gold.md.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TableRef:
    """A physical table's schema and name within the configured catalog.

    Attributes:
        schema: Unity Catalog schema, e.g. "nih_gold". For DuckDB this is
            used as a schema namespace too (`nih_gold.fact_alarms`), kept
            identical across backends so tool SQL is backend-agnostic.
        table: Physical table (or view) name within that schema.
    """

    schema: str
    table: str


# --- nih_gold: analysis-ready, agent/Power-BI-facing tables ---
GOLD_TABLES: dict[str, TableRef] = {
    "dim_site": TableRef("nih_gold", "dim_site"),
    "dim_cell": TableRef("nih_gold", "dim_cell"),
    "topology_edges": TableRef("nih_gold", "topology_edges"),
    "fact_cell_kpi_15m": TableRef("nih_gold", "fact_cell_kpi_15m"),
    "fact_site_kpi_15m": TableRef("nih_gold", "fact_site_kpi_15m"),
    "fact_transport_5m": TableRef("nih_gold", "fact_transport_5m"),
    "fact_ring_transport_15m": TableRef("nih_gold", "fact_ring_transport_15m"),
    "fact_alarms": TableRef("nih_gold", "fact_alarms"),
    "fact_changes": TableRef("nih_gold", "fact_changes"),
    "fact_tickets": TableRef("nih_gold", "fact_tickets"),
    "fact_care_contacts": TableRef("nih_gold", "fact_care_contacts"),
    "fact_dispatches": TableRef("nih_gold", "fact_dispatches"),
    "fact_events_context": TableRef("nih_gold", "fact_events_context"),
    "mart_network_health_15m": TableRef("nih_gold", "mart_network_health_15m"),
}

# --- nih_silver: tables tools must read directly (not exposed as gold) ---
SILVER_TABLES: dict[str, TableRef] = {
    # The portable reimplementation of fn_csr_sw_asof (see
    # nih.tools.changes._csr_sw_asof_rows) joins these two.
    "inventory_sw_history": TableRef("nih_silver", "inventory_sw_history"),
    "inventory_transport_nodes": TableRef("nih_silver", "inventory_transport_nodes"),
    "inventory_cell_neighbors": TableRef("nih_silver", "inventory_cell_neighbors"),
    # ctx_weather_hourly has no gold counterpart; context.get_weather_alerts
    # reads it directly.
    "ctx_weather_hourly": TableRef("nih_silver", "ctx_weather_hourly"),
    # nih_gold.fact_cell_kpi_15m is dense/pre-aggregated but does NOT carry
    # file_received_ts_local forward (confirmed in
    # docs/data_dictionary_gold.md's column list) -- the cell-PM
    # late-arrival leakage rule can only be enforced against this silver
    # table, so nih.tools.network reads it directly rather than the gold
    # fact table.
    "pm_cell_15min": TableRef("nih_silver", "pm_cell_15min"),
}

# --- nih_reference: static reference tables (always visible, no as_of) ---
REFERENCE_TABLES: dict[str, TableRef] = {
    "taxonomy": TableRef("nih_reference", "taxonomy"),
    "action_catalog": TableRef("nih_reference", "action_catalog"),
    "kpi_definitions": TableRef("nih_reference", "kpi_definitions"),
}

TABLE_MAP: dict[str, TableRef] = {
    **GOLD_TABLES,
    **SILVER_TABLES,
    **REFERENCE_TABLES,
}


def resolve(logical_name: str) -> TableRef:
    """Resolve a logical table name to its physical schema/table.

    Args:
        logical_name: Short name used throughout `nih.tools`, e.g.
            "fact_alarms".

    Returns:
        The matching `TableRef`.

    Raises:
        KeyError: If `logical_name` isn't a known table. The message lists
            every valid name so a typo is easy to spot.
    """
    try:
        return TABLE_MAP[logical_name]
    except KeyError as exc:
        valid = ", ".join(sorted(TABLE_MAP))
        raise KeyError(
            f"unknown logical table name {logical_name!r}; valid names are: {valid}"
        ) from exc
