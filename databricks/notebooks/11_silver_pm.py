# Databricks notebook source
# MAGIC %md
# MAGIC # 11 · Silver PM (performance management)
# MAGIC
# MAGIC **Purpose:** Type `pm_cell_15min` and `pm_transport_5min`, add
# MAGIC UTC/local pairs, add late-arrival tracking where the source supports it,
# MAGIC and build `nih_silver.pm_gaps` -- the audit table of missing
# MAGIC cell x 15-min / link x 5-min intervals, for gold's dense-grid fact
# MAGIC tables (21_gold_facts) to flag.
# MAGIC
# MAGIC **Inputs:** job/notebook widget `catalog`; `nih_bronze.pm_cell_15min`,
# MAGIC `nih_bronze.pm_transport_5min`; `nih_silver.inventory_cells` and
# MAGIC `inventory_transport_links` (10_silver_inventory) for the entity lists
# MAGIC the expected time grids are built over.
# MAGIC
# MAGIC **Outputs:** `nih_silver.{pm_cell_15min, pm_transport_5min, pm_gaps}`.
# MAGIC
# MAGIC **Assumptions:** `10_silver_inventory` has already run this job.
# MAGIC
# MAGIC **How to rerun:** safe to rerun -- every table is overwritten.
# MAGIC
# MAGIC **Known data-quality traps confirmed directly against the bronze CSVs**
# MAGIC **(not just the README's prose) before writing this notebook:**
# MAGIC - Vendor B cells (Southfield/Eastbrook rings) are missing exactly
# MAGIC   2026-10-20 03:00/03:15/03:30 (45 min) -- confirmed present on a
# MAGIC   Vendor A cell in the same window.
# MAGIC - All transport links are missing exactly 2026-10-25 02:00 through
# MAGIC   02:25 (30 min, 6 x 5-min intervals) -- a collector-wide outage.
# MAGIC - `pm_transport_5min` has **no `file_received_ts` column** in the
# MAGIC   source (confirmed via header) -- `arrival_delay_min` is therefore only
# MAGIC   computed for `pm_cell_15min`, where the column exists.

# COMMAND ----------

# MAGIC %run ./_common

# COMMAND ----------

# MAGIC %run ./_transforms

# COMMAND ----------

dbutils.widgets.text("catalog", "dbx_migration_poc", "Unity Catalog catalog")
catalog = dbutils.widgets.get("catalog")

logger = configure_logging("nih.11_silver_pm")

# COMMAND ----------

# Step 1 - Dataset window and known gap windows (local time), confirmed by
# directly scanning the bronze CSVs -- see the header docstring.
DATASET_START_LOCAL = "2026-10-03 00:00:00"
CELL_GRID_END_LOCAL = "2026-10-31 23:45:00"  # last 15-min interval before Nov
LINK_GRID_END_LOCAL = "2026-10-31 23:55:00"  # last 5-min interval before Nov

VENDOR_B_GAP_WINDOW = ("vendor_b_ems_outage", "2026-10-20 03:00:00", "2026-10-20 03:30:00")
TRANSPORT_GAP_WINDOW = (
    "transport_collector_outage",
    "2026-10-25 02:00:00",
    "2026-10-25 02:25:00",
)

# Step 2 - Column casts per data_dictionary.csv.
PM_CELL_CAST_MAP: dict[str, str] = {
    "ts_local": "timestamp",
    "rrc_conn_att": "int",
    "rrc_conn_succ": "int",
    "rrc_setup_sr_pct": "double",
    "sess_rel_total": "int",
    "sess_rel_abnormal": "int",
    "sess_drop_rate_pct": "double",
    "prb_util_dl_pct": "double",
    "dl_volume_gb": "double",
    "avg_active_users": "double",
    "dl_user_thp_mbps": "double",
    "user_plane_latency_ms": "double",
    "ho_att": "int",
    "ho_succ": "int",
    "ho_sr_pct": "double",
    "ul_noise_rise_db": "double",
    "cell_avail_pct": "double",
    "file_received_ts": "timestamp",
}
PM_TRANSPORT_CAST_MAP: dict[str, str] = {
    "ts_local": "timestamp",
    "util_out_pct": "double",
    "latency_ms": "double",
    "jitter_ms": "double",
    "loss_pct": "double",
    "out_queue_drops": "int",
    "in_crc_errors": "int",
    "bfd_flaps": "int",
}

# COMMAND ----------

# Step 3 - pm_cell_15min: cast, log unparseable values, add arrival tracking.
raw_pm_cell = drop_audit_columns(spark.table(f"`{catalog}`.`nih_bronze`.`pm_cell_15min`"))
pm_cell = cast_columns(raw_pm_cell, PM_CELL_CAST_MAP)

cell_failures = count_unparseable_values(raw_pm_cell, pm_cell, list(PM_CELL_CAST_MAP))
if cell_failures:
    logger.warning("unparseable values in pm_cell_15min: %s", cell_failures)

# file_received_ts -> arrival tracking. Both ts_local and file_received_ts
# are local market time (the dataset's one UTC table is fm_alarms, not PM).
pm_cell = pm_cell.withColumn(
    "arrival_delay_min",
    (F.unix_timestamp("file_received_ts") - F.unix_timestamp("ts_local")) / 60.0,
)
pm_cell = add_dual_tz_columns(pm_cell, "file_received_ts", source_is_utc=False).drop(
    "file_received_ts"
)

# COMMAND ----------

# Step 3b - Build ts_utc explicitly. Unlike other time columns, "ts_local"
# keeps its own name rather than being replaced by a `_local`/`_utc` pair --
# it is already the unambiguous, self-describing name used throughout the
# data dictionary and query library, so we only add the missing "ts_utc"
# counterpart alongside it.
pm_cell = pm_cell.withColumn(
    "ts_utc", F.col("ts_local") - F.expr(f"INTERVAL '{MARKET_UTC_OFFSET_HOURS}' HOURS")
)

# COMMAND ----------

# Step 4 - pm_transport_5min: cast, log unparseable values, add ts_utc.
raw_pm_transport = drop_audit_columns(
    spark.table(f"`{catalog}`.`nih_bronze`.`pm_transport_5min`")
)
pm_transport = cast_columns(raw_pm_transport, PM_TRANSPORT_CAST_MAP)

transport_failures = count_unparseable_values(
    raw_pm_transport, pm_transport, list(PM_TRANSPORT_CAST_MAP)
)
if transport_failures:
    logger.warning("unparseable values in pm_transport_5min: %s", transport_failures)

pm_transport = pm_transport.withColumn(
    "ts_utc", F.col("ts_local") - F.expr(f"INTERVAL '{MARKET_UTC_OFFSET_HOURS}' HOURS")
)

# COMMAND ----------

# Step 5 - Gap detection. Build the expected cell x 15-min and link x 5-min
# grids from silver inventory (10_silver_inventory), anti-join against the
# actual PM tables, and label each missing interval with a best-guess reason.
cell_ids = spark.table(f"`{catalog}`.`nih_silver`.`inventory_cells`").select("cell_id")
link_ids = spark.table(f"`{catalog}`.`nih_silver`.`inventory_transport_links`").select(
    "link_id"
)

cell_grid = expected_time_grid(
    spark, cell_ids, "cell_id", DATASET_START_LOCAL, CELL_GRID_END_LOCAL, 15
)
link_grid = expected_time_grid(
    spark, link_ids, "link_id", DATASET_START_LOCAL, LINK_GRID_END_LOCAL, 5
)

cell_gaps = detect_gaps(
    cell_grid, pm_cell, "cell_id", "ts_local", "cell", [VENDOR_B_GAP_WINDOW]
)
link_gaps = detect_gaps(
    link_grid, pm_transport, "link_id", "ts_local", "link", [TRANSPORT_GAP_WINDOW]
)
pm_gaps = cell_gaps.unionByName(link_gaps)

# COMMAND ----------

# Step 6 - Write pm_cell_15min, pm_transport_5min, pm_gaps.
results: list[tuple[str, int, int, str]] = []

write_delta_table(
    pm_cell,
    catalog,
    "nih_silver",
    "pm_cell_15min",
    "Silver: cell x 15-min RAN KPIs, typed, with ts_utc and arrival_delay_min "
    "(file_received_ts_local/_utc) for replay-safe as_of filtering.",
    cluster_by=["cell_id", "ts_local"],
)
pm_cell_count = spark.table(f"`{catalog}`.`nih_silver`.`pm_cell_15min`").count()
results.append(("pm_cell_15min", 416_194, pm_cell_count, "OK" if pm_cell_count == 416_194 else "MISMATCH"))

write_delta_table(
    pm_transport,
    catalog,
    "nih_silver",
    "pm_transport_5min",
    "Silver: link x 5-min transport KPIs, typed, with ts_utc. No "
    "file_received_ts in source -- arrival_delay_min is not computable here.",
    cluster_by=["link_id", "ts_local"],
)
pm_transport_count = spark.table(f"`{catalog}`.`nih_silver`.`pm_transport_5min`").count()
results.append(
    (
        "pm_transport_5min",
        459_030,
        pm_transport_count,
        "OK" if pm_transport_count == 459_030 else "MISMATCH",
    )
)

write_delta_table(
    pm_gaps,
    catalog,
    "nih_silver",
    "pm_gaps",
    "Silver: audit of missing cell x 15-min / link x 5-min intervals, with a "
    "best-guess reason (vendor_b_ems_outage, transport_collector_outage, or "
    "random). Consumed by 21_gold_facts to build dense fact grids with an "
    "is_gap flag.",
    cluster_by=["entity_type", "entity_id"],
)
pm_gaps_count = spark.table(f"`{catalog}`.`nih_silver`.`pm_gaps`").count()
logger.info("pm_gaps rows: %d", pm_gaps_count)

for table, expected_count, actual_count, status in results:
    logger.info(
        "wrote %s: expected=%d actual=%d status=%s", table, expected_count, actual_count, status
    )

# COMMAND ----------

# MAGIC %md
# MAGIC ## Row-count validation
# MAGIC `pm_gaps`' own row count has no fixed expectation (it's the gap list
# MAGIC itself) -- its sanity check (matching the known gap windows plus ~0.3%
# MAGIC random) lives in `30_data_quality_eda.py`.

# COMMAND ----------

validate_row_counts(results)
