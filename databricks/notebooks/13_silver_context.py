# Databricks notebook source
# MAGIC %md
# MAGIC # 13 · Silver context
# MAGIC
# MAGIC **Purpose:** Type and clean the context tables -- venues, events,
# MAGIC weather -- from `nih_bronze` into `nih_silver`. No site joins happen
# MAGIC here: venue-proximate-site resolution (haversine) is a gold concern
# MAGIC (`fact_events_context`, 21_gold_facts), since it needs `VENUE_RADIUS_KM`
# MAGIC and `dim_site`, both gold-layer things.
# MAGIC
# MAGIC **Inputs:** job/notebook widget `catalog`; `nih_bronze.{ctx_venues,
# MAGIC ctx_events, ctx_weather_hourly}`.
# MAGIC
# MAGIC **Outputs:** `nih_silver.{ctx_venues, ctx_events, ctx_weather_hourly}`.
# MAGIC
# MAGIC **Assumptions:** `nih_data_foundation` (M2-A) has already run.
# MAGIC
# MAGIC **How to rerun:** safe to rerun -- every table is overwritten.

# COMMAND ----------

# MAGIC %run ./_common

# COMMAND ----------

# MAGIC %run ./_transforms

# COMMAND ----------

dbutils.widgets.text("catalog", "dbx_migration_poc", "Unity Catalog catalog")
catalog = dbutils.widgets.get("catalog")

logger = configure_logging("nih.13_silver_context")

# COMMAND ----------

# Step 1 - Column casts per data_dictionary.csv.
CAST_MAPS: dict[str, dict[str, str]] = {
    "ctx_venues": {
        "capacity": "int",
        "latitude": "double",
        "longitude": "double",
    },
    "ctx_events": {
        "doors_open_local": "timestamp",
        "start_local": "timestamp",
        "end_local": "timestamp",
        "expected_attendance": "int",
        "actual_attendance": "int",
    },
    "ctx_weather_hourly": {
        "ts_local": "timestamp",
        "temp_f": "double",
        "precip_in": "double",
        "wind_mph": "double",
        "gust_mph": "double",
    },
}

ingested_tables: dict[str, DataFrame] = {}
for table, cast_map in CAST_MAPS.items():
    raw_df = drop_audit_columns(spark.table(f"`{catalog}`.`nih_bronze`.`{table}`"))
    cast_df = cast_columns(raw_df, cast_map)
    failures = count_unparseable_values(raw_df, cast_df, list(cast_map))
    if failures:
        logger.warning("unparseable values in %s: %s", table, failures)
    ingested_tables[table] = cast_df

# COMMAND ----------

# Step 2 - ctx_events: doors_open_local/start_local/end_local are already
# suffixed "_local" (like tt_tickets), so add the missing "_utc" counterpart
# for each rather than using the generic bare-column helper.
events = ingested_tables["ctx_events"]
for base in ("doors_open", "start", "end"):
    events = events.withColumn(
        f"{base}_utc",
        F.col(f"{base}_local") - F.expr(f"INTERVAL '{MARKET_UTC_OFFSET_HOURS}' HOURS"),
    )

# COMMAND ----------

# Step 3 - ctx_weather_hourly: ts_local keeps its name (shared vocabulary
# with pm_cell_15min/pm_transport_5min); add the missing "ts_utc".
weather = ingested_tables["ctx_weather_hourly"]
weather = weather.withColumn(
    "ts_utc", F.col("ts_local") - F.expr(f"INTERVAL '{MARKET_UTC_OFFSET_HOURS}' HOURS")
)

# COMMAND ----------

# Step 4 - Write every table, comment it, and validate row counts (no
# dedup/filtering at this layer, so counts match bronze exactly).
EXPECTED_ROW_COUNTS: dict[str, int] = {
    "ctx_venues": 2,
    "ctx_events": 6,
    "ctx_weather_hourly": 1_394,
}

results: list[tuple[str, int, int, str]] = []
for table, df in (
    ("ctx_venues", ingested_tables["ctx_venues"]),
    ("ctx_events", events),
    ("ctx_weather_hourly", weather),
):
    target = write_delta_table(
        df,
        catalog,
        "nih_silver",
        table,
        f"Silver: {table}, typed, local/utc pairs on time columns.",
    )
    actual_count = spark.table(target).count()
    expected_count = EXPECTED_ROW_COUNTS[table]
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
