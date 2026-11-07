# Databricks notebook source
# MAGIC %md
# MAGIC # 01 · Bronze load
# MAGIC
# MAGIC **Purpose:** Load the 18 raw CSV tables from
# MAGIC `qih_telecom_synthetic_v1/bronze/` (staged in the `nih_bronze.raw_files`
# MAGIC volume -- see `scripts/upload_raw.md`) into `nih_bronze.*` Delta
# MAGIC tables, faithfully: every column stays a string, nothing is cast or
# MAGIC cleaned here. Casting and cleaning happen in silver (M2-B).
# MAGIC
# MAGIC **Inputs:** job/notebook widget `catalog`; CSVs under
# MAGIC `/Volumes/<catalog>/nih_bronze/raw_files/bronze/*.csv`; column
# MAGIC descriptions from
# MAGIC `/Volumes/<catalog>/nih_bronze/raw_files/reference/data_dictionary.csv`.
# MAGIC
# MAGIC **Outputs:** 18 Delta tables in `<catalog>.nih_bronze`, each with audit
# MAGIC columns `_source_file`, `_ingested_at_utc`, `_row_hash`, table/column
# MAGIC comments from the data dictionary, and a printed row-count validation
# MAGIC summary.
# MAGIC
# MAGIC **Assumptions:** `00_setup_schemas_volumes` has already run and the raw
# MAGIC files have already been uploaded to the volume.
# MAGIC
# MAGIC **How to rerun:** safe to rerun -- every table is overwritten
# MAGIC (`mode("overwrite")`), so reruns are idempotent.

# COMMAND ----------

# MAGIC %run ./_common

# COMMAND ----------

from datetime import UTC, datetime

dbutils.widgets.text("catalog", "dbx_migration_poc", "Unity Catalog catalog")
catalog = dbutils.widgets.get("catalog")

logger = configure_logging("nih.01_bronze_load")

# COMMAND ----------

# Step 1 - Expected row counts, straight from
# qih_telecom_synthetic_v1/README.md ("Bronze tables" section). A mismatch on
# tt_tickets usually means the multiLine/escape CSV options were not applied.
EXPECTED_BRONZE_ROW_COUNTS: dict[str, int] = {
    "inventory_sites": 50,
    "inventory_cells": 150,
    "inventory_transport_nodes": 55,
    "inventory_transport_links": 55,
    "inventory_sw_history": 81,
    "inventory_vendors": 5,
    "inventory_cell_neighbors": 1_200,
    "pm_cell_15min": 416_194,
    "pm_transport_5min": 459_030,
    "fm_alarms": 1_198,
    "tt_tickets": 67,
    "chg_changes": 37,
    "chg_change_targets": 241,
    "fo_dispatches": 23,
    "care_contacts": 1_438,
    "ctx_venues": 2,
    "ctx_events": 6,
    "ctx_weather_hourly": 1_394,
}

RAW_BRONZE_BASE = f"/Volumes/{catalog}/nih_bronze/raw_files/bronze"

# COMMAND ----------

# Step 2 - Load the data dictionary once; reused to comment every table below.
dictionary_df = load_data_dictionary(catalog).cache()

# COMMAND ----------

# Step 3 - Load each bronze table: read -> add audit columns -> overwrite as
# Delta -> comment table + columns from the data dictionary -> record its
# row count for the validation summary.
ingested_at_utc = datetime.now(UTC)
results: list[tuple[str, int, int, str]] = []

for table, expected_count in EXPECTED_BRONZE_ROW_COUNTS.items():
    source_path = f"{RAW_BRONZE_BASE}/{table}.csv"
    df = read_source_csv(source_path)
    df_audited = add_audit_columns(df, ingested_at_utc)

    target = f"`{catalog}`.`nih_bronze`.`{table}`"
    df_audited.write.format("delta").mode("overwrite").option(
        "overwriteSchema", "true"
    ).saveAsTable(target)

    spark.sql(
        f"COMMENT ON TABLE {target} IS "
        f"'Bronze: faithful load of qih_telecom_synthetic_v1/bronze/{table}.csv "
        f"(all source columns as string; see nih_reference.data_dictionary "
        f"for column descriptions).'"
    )
    apply_column_comments(catalog, "nih_bronze", table, "bronze", dictionary_df)

    actual_count = spark.table(target).count()
    status = "OK" if actual_count == expected_count else "MISMATCH"
    results.append((table, expected_count, actual_count, status))
    logger.info(
        "loaded %s: expected=%d actual=%d status=%s",
        table,
        expected_count,
        actual_count,
        status,
    )

# COMMAND ----------

# MAGIC %md
# MAGIC ## Row-count validation
# MAGIC Fails this task (raises `AssertionError`) if any table's row count
# MAGIC doesn't match `qih_telecom_synthetic_v1/README.md`.

# COMMAND ----------

validate_row_counts(results)
