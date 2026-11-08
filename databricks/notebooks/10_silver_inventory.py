# Databricks notebook source
# MAGIC %md
# MAGIC # 10 · Silver inventory
# MAGIC
# MAGIC **Purpose:** Type and clean the seven inventory tables (sites, cells,
# MAGIC transport nodes, transport links, router software history, vendors,
# MAGIC cell neighbors) from `nih_bronze` into `nih_silver`, per the dtypes in
# MAGIC `qih_telecom_synthetic_v1/reference/data_dictionary.csv`. No dedup or
# MAGIC time-window logic lives here -- just casting, timezone pairs on the
# MAGIC software-history window, and the software-build leakage guard.
# MAGIC
# MAGIC **Inputs:** job/notebook widget `catalog`; `nih_bronze.inventory_*`.
# MAGIC
# MAGIC **Outputs:** `nih_silver.{inventory_sites, inventory_cells,
# MAGIC inventory_transport_nodes, inventory_transport_links,
# MAGIC inventory_sw_history, inventory_vendors, inventory_cell_neighbors}`,
# MAGIC row counts unchanged from bronze, plus a row-count validation summary.
# MAGIC
# MAGIC **Assumptions:** `nih_data_foundation` (M2-A) has already run.
# MAGIC
# MAGIC **How to rerun:** safe to rerun -- every table is overwritten.
# MAGIC
# MAGIC **Leakage guard (CLAUDE.md section 5 / docs/05_data_plan.md):**
# MAGIC `inventory_transport_nodes.current_sw_build` is the router's
# MAGIC *end-of-period* software state (i.e. after the 31 Oct CHG-1027-014
# MAGIC rollback) -- using it for a point-in-time lookup at an earlier `as_of`
# MAGIC would leak the future. It is renamed `sw_build_end_of_period` here and
# MAGIC **must never be exposed in gold**; point-in-time software state comes
# MAGIC only from `inventory_sw_history` via `nih_gold.fn_csr_sw_asof` (20_gold).

# COMMAND ----------

# MAGIC %run ./_common

# COMMAND ----------

# MAGIC %run ./_transforms

# COMMAND ----------

dbutils.widgets.text("catalog", "dbx_migration_poc", "Unity Catalog catalog")
catalog = dbutils.widgets.get("catalog")

logger = configure_logging("nih.10_silver_inventory")

# COMMAND ----------

# Step 1 - Column casts per data_dictionary.csv. Only columns that need a
# type other than string are listed; everything else passes through as-is.
# (inventory_transport_nodes and inventory_vendors have no non-string
# columns, so they get no cast map.)
CAST_MAPS: dict[str, dict[str, str]] = {
    "inventory_sites": {
        "latitude": "double",
        "longitude": "double",
        "commissioned_year": "int",
    },
    "inventory_cells": {
        "azimuth_deg": "int",
        "bandwidth_mhz": "int",
    },
    "inventory_transport_links": {
        "port_speed_mbps": "int",
        "shaped_rate_mbps": "int",
    },
    "inventory_sw_history": {
        "effective_from": "timestamp",
        "effective_to": "timestamp",
    },
    "inventory_cell_neighbors": {
        "distance_km": "double",
        "avg_daily_ho_att": "int",
    },
}

# Expected row counts -- identical to bronze, since this layer only casts
# and renames (no dedup, no filtering).
EXPECTED_SILVER_ROW_COUNTS: dict[str, int] = {
    "inventory_sites": 50,
    "inventory_cells": 150,
    "inventory_transport_nodes": 55,
    "inventory_transport_links": 55,
    "inventory_sw_history": 81,
    "inventory_vendors": 5,
    "inventory_cell_neighbors": 1_200,
}

# COMMAND ----------

# Step 2 - Load each bronze inventory table, cast, log any unparseable
# values, and collect the typed DataFrame for Step 3's writes.
ingested_tables: dict[str, DataFrame] = {}
unparseable_report: dict[str, dict[str, int]] = {}

for table in EXPECTED_SILVER_ROW_COUNTS:
    raw_df = drop_audit_columns(spark.table(f"`{catalog}`.`nih_bronze`.`{table}`"))
    cast_map = CAST_MAPS.get(table, {})
    cast_df = cast_columns(raw_df, cast_map)

    if cast_map:
        failures = count_unparseable_values(raw_df, cast_df, list(cast_map))
        if failures:
            unparseable_report[table] = failures
            logger.warning("unparseable values in %s: %s", table, failures)

    ingested_tables[table] = cast_df

# COMMAND ----------

# Step 3 - Table-specific cleanup beyond plain casting.

# 3a - inventory_sw_history: add local/utc pairs for the two window columns
# (source is local market time, like every table except fm_alarms), then
# drop the now-ambiguous bare column names.
sw_history = ingested_tables["inventory_sw_history"]
sw_history = add_dual_tz_columns(sw_history, "effective_from", source_is_utc=False).drop(
    "effective_from"
)
sw_history = add_dual_tz_columns(sw_history, "effective_to", source_is_utc=False).drop(
    "effective_to"
)
ingested_tables["inventory_sw_history"] = sw_history

# 3b - inventory_transport_nodes: leakage guard (see header docstring).
transport_nodes = ingested_tables["inventory_transport_nodes"]
transport_nodes = transport_nodes.withColumnRenamed(
    "current_sw_build", "sw_build_end_of_period"
)
ingested_tables["inventory_transport_nodes"] = transport_nodes

# COMMAND ----------

# Step 4 - Write each table, comment it, and validate its row count.
TABLE_COMMENTS: dict[str, str] = {
    "inventory_sites": "Silver: 50 sites, typed, one row per site_id.",
    "inventory_cells": "Silver: 150 cells, typed, one row per cell_id.",
    "inventory_transport_nodes": (
        "Silver: 55 transport nodes (50 CSR + 5 AGG). sw_build_end_of_period "
        "(renamed from current_sw_build) is END-OF-PERIOD state and MUST "
        "NEVER be exposed in gold -- use nih_gold.fn_csr_sw_asof instead."
    ),
    "inventory_transport_links": "Silver: 55 transport links, typed.",
    "inventory_sw_history": (
        "Silver: router software build history, local/utc pairs on the "
        "effective window; effective_to_local/_utc NULL means still active."
    ),
    "inventory_vendors": "Silver: 5 vendors/providers, no casts needed.",
    "inventory_cell_neighbors": "Silver: 1,200 cell-neighbor relations, typed.",
}

results: list[tuple[str, int, int, str]] = []
for table, expected_count in EXPECTED_SILVER_ROW_COUNTS.items():
    target = write_delta_table(
        ingested_tables[table],
        catalog,
        "nih_silver",
        table,
        TABLE_COMMENTS[table],
    )
    actual_count = spark.table(target).count()
    status = "OK" if actual_count == expected_count else "MISMATCH"
    results.append((table, expected_count, actual_count, status))
    logger.info(
        "wrote %s: expected=%d actual=%d status=%s",
        table,
        expected_count,
        actual_count,
        status,
    )

# COMMAND ----------

# MAGIC %md
# MAGIC ## Row-count validation

# COMMAND ----------

validate_row_counts(results)
