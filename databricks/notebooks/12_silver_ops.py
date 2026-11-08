# Databricks notebook source
# MAGIC %md
# MAGIC # 12 · Silver ops
# MAGIC
# MAGIC **Purpose:** Type and clean the operational tables -- alarms (dedupe +
# MAGIC time), tickets, changes (+ target resolution), dispatches, care
# MAGIC contacts -- from `nih_bronze` into `nih_silver`.
# MAGIC
# MAGIC **Inputs:** job/notebook widget `catalog`; `nih_bronze.{fm_alarms,
# MAGIC tt_tickets, chg_changes, chg_change_targets, fo_dispatches,
# MAGIC care_contacts}`; `nih_silver.{inventory_sites, inventory_transport_nodes,
# MAGIC inventory_cells}` (10_silver_inventory) for change-target resolution.
# MAGIC
# MAGIC **Outputs:** `nih_silver.{fm_alarms, fm_alarms_duplicates, tt_tickets,
# MAGIC chg_changes, chg_change_targets, fo_dispatches, care_contacts}`.
# MAGIC
# MAGIC **Assumptions:** `10_silver_inventory` has already run this job.
# MAGIC
# MAGIC **How to rerun:** safe to rerun -- every table is overwritten.
# MAGIC
# MAGIC **Rules applied here (CLAUDE.md section 5 / docs/05_data_plan.md):**
# MAGIC - `fm_alarms` is deduped on `(ne_id, managed_object, probable_cause,
# MAGIC   specific_problem, event_time_utc)`, keeping the earliest
# MAGIC   `received_time_utc`; removed rows go to `fm_alarms_duplicates` with a
# MAGIC   `kept_alarm_id` pointer. `managed_object` is in the key because one
# MAGIC   `ne_id` can raise several genuinely distinct simultaneous alarms
# MAGIC   against different managed objects -- without it, 29 of 34 "duplicate"
# MAGIC   groups were actually distinct real alarms (e.g. a site's AL/BL/CL
# MAGIC   cells all going out of service in the same second).
# MAGIC - `category_reported` and `parent_ticket_id` are kept exactly as typed
# MAGIC   by the reporting engineer -- never reinterpreted as ground truth.
# MAGIC - `chg_change_targets.target_id` is resolved to `site_id`/`ring_id`
# MAGIC   (three target types: `CSR`, `SITE`, `CELL` -- confirmed by inspecting
# MAGIC   the bronze CSV directly).
# MAGIC - `care_contacts.has_serving_site` flags the ~15% of contacts with no
# MAGIC   serving site, documented rather than silently joined away.

# COMMAND ----------

# MAGIC %run ./_common

# COMMAND ----------

# MAGIC %run ./_transforms

# COMMAND ----------

from pyspark.sql.window import Window

dbutils.widgets.text("catalog", "dbx_migration_poc", "Unity Catalog catalog")
catalog = dbutils.widgets.get("catalog")

logger = configure_logging("nih.12_silver_ops")

# COMMAND ----------

# Step 1 - Column casts per data_dictionary.csv.
CAST_MAPS: dict[str, dict[str, str]] = {
    "fm_alarms": {
        "event_time_utc": "timestamp",
        "cleared_time_utc": "timestamp",
        "received_time_utc": "timestamp",
    },
    "tt_tickets": {
        "created_ts_local": "timestamp",
        "resolved_ts_local": "timestamp",
        "closed_ts_local": "timestamp",
    },
    "chg_changes": {
        "planned_start": "timestamp",
        "planned_end": "timestamp",
        "actual_start": "timestamp",
        "actual_end": "timestamp",
        "target_count": "int",
    },
    "chg_change_targets": {},
    "fo_dispatches": {
        "dispatched_ts": "timestamp",
        "arrived_ts": "timestamp",
        "completed_ts": "timestamp",
    },
    "care_contacts": {
        "contact_ts_local": "timestamp",
    },
}

ingested_tables: dict[str, DataFrame] = {}
for table, cast_map in CAST_MAPS.items():
    raw_df = drop_audit_columns(spark.table(f"`{catalog}`.`nih_bronze`.`{table}`"))
    cast_df = cast_columns(raw_df, cast_map)
    if cast_map:
        failures = count_unparseable_values(raw_df, cast_df, list(cast_map))
        if failures:
            logger.warning("unparseable values in %s: %s", table, failures)
    ingested_tables[table] = cast_df

# COMMAND ----------

# Step 2 - fm_alarms: event_time_utc/cleared_time_utc/received_time_utc are
# already UTC and already named with the "_utc" suffix (unlike other tables),
# so we only need to add the missing "_local" counterpart for each, plus the
# arrival-delay measure.
alarms = ingested_tables["fm_alarms"]
for base in ("event_time", "cleared_time", "received_time"):
    alarms = alarms.withColumn(
        f"{base}_local",
        F.col(f"{base}_utc") + F.expr(f"INTERVAL '{MARKET_UTC_OFFSET_HOURS}' HOURS"),
    )
alarms = alarms.withColumn(
    "arrival_delay_min",
    (F.unix_timestamp("received_time_utc") - F.unix_timestamp("event_time_utc")) / 60.0,
)

# COMMAND ----------

# Step 3 - Dedupe fm_alarms on (ne_id, managed_object, probable_cause,
# specific_problem, event_time_utc), keeping the earliest received_time_utc
# (tie-broken by alarm_id for determinism). managed_object is part of the key
# because one ne_id can raise several genuinely distinct simultaneous alarms
# against different managed objects (e.g. MKC006's cells AL/BL/CL all going
# out of service in the same second is 3 real alarms, not 1 duplicated 3x) --
# confirmed by inspecting the "duplicate" groups directly: without
# managed_object, 29 of 34 groups were actually distinct real alarms.
# Duplicates are written to an audit table rather than silently dropped.
DEDUP_KEY_COLS = [
    "ne_id",
    "managed_object",
    "probable_cause",
    "specific_problem",
    "event_time_utc",
]

dedup_window = Window.partitionBy(*DEDUP_KEY_COLS).orderBy(
    F.col("received_time_utc").asc(), F.col("alarm_id").asc()
)
ranked_alarms = alarms.withColumn("_rank", F.row_number().over(dedup_window))

alarms_kept = ranked_alarms.filter(F.col("_rank") == 1).drop("_rank")
alarms_duplicate_candidates = ranked_alarms.filter(F.col("_rank") > 1).drop("_rank")

kept_lookup = alarms_kept.select(*DEDUP_KEY_COLS, F.col("alarm_id").alias("kept_alarm_id"))
alarms_duplicates = alarms_duplicate_candidates.join(kept_lookup, on=DEDUP_KEY_COLS, how="left")

logger.info(
    "fm_alarms: %d rows kept, %d duplicates removed",
    alarms_kept.count(),
    alarms_duplicates.count(),
)

# COMMAND ----------

# Step 4 - tt_tickets: created_ts_local/resolved_ts_local/closed_ts_local are
# already local and already named with the "_local" suffix, so we only add
# the missing "_utc" counterpart for each.
tickets = ingested_tables["tt_tickets"]
for base in ("created_ts", "resolved_ts", "closed_ts"):
    tickets = tickets.withColumn(
        f"{base}_utc",
        F.col(f"{base}_local") - F.expr(f"INTERVAL '{MARKET_UTC_OFFSET_HOURS}' HOURS"),
    )

# COMMAND ----------

# Step 5 - chg_changes: planned_start/planned_end/actual_start/actual_end are
# bare (un-suffixed) local-time columns, so use the generic dual-tz helper
# and drop the now-ambiguous bare names.
changes = ingested_tables["chg_changes"]
for col in ("planned_start", "planned_end", "actual_start", "actual_end"):
    changes = add_dual_tz_columns(changes, col, source_is_utc=False).drop(col)

# COMMAND ----------

# Step 6 - chg_change_targets: resolve target_id -> site_id/ring_id. Three
# target_type values exist (confirmed in the bronze CSV): CSR (target_id is
# a transport node_id), SITE (target_id is already a site_id), CELL
# (target_id is a cell_id).
sites = spark.table(f"`{catalog}`.`nih_silver`.`inventory_sites`").select("site_id", "ring_id")
csr_nodes = (
    spark.table(f"`{catalog}`.`nih_silver`.`inventory_transport_nodes`")
    .filter(F.col("node_type") == "CSR")
    .select(
        F.col("node_id").alias("target_id"),
        F.col("site_id").alias("csr_site_id"),
        F.col("ring_id").alias("csr_ring_id"),
    )
)
cells = spark.table(f"`{catalog}`.`nih_silver`.`inventory_cells`").select(
    F.col("cell_id").alias("target_id"), F.col("site_id").alias("cell_site_id")
)

change_targets = (
    ingested_tables["chg_change_targets"]
    .join(csr_nodes, on="target_id", how="left")
    .join(cells, on="target_id", how="left")
)
change_targets = change_targets.withColumn(
    "site_id",
    F.when(F.col("target_type") == "CSR", F.col("csr_site_id"))
    .when(F.col("target_type") == "SITE", F.col("target_id"))
    .when(F.col("target_type") == "CELL", F.col("cell_site_id")),
)
change_targets = change_targets.join(
    sites.withColumnRenamed("ring_id", "site_ring_id"), on="site_id", how="left"
)
change_targets = (
    change_targets.withColumn(
        "ring_id",
        F.when(F.col("target_type") == "CSR", F.col("csr_ring_id")).otherwise(
            F.col("site_ring_id")
        ),
    )
    .drop("csr_site_id", "csr_ring_id", "cell_site_id", "site_ring_id")
)

# COMMAND ----------

# Step 7 - fo_dispatches: bare local-time columns, generic dual-tz helper.
dispatches = ingested_tables["fo_dispatches"]
for col in ("dispatched_ts", "arrived_ts", "completed_ts"):
    dispatches = add_dual_tz_columns(dispatches, col, source_is_utc=False).drop(col)

# COMMAND ----------

# Step 8 - care_contacts: contact_ts_local is already suffixed "_local", add
# the missing "_utc" counterpart; flag the documented ~15% with no site.
care_contacts = ingested_tables["care_contacts"]
care_contacts = care_contacts.withColumn(
    "contact_ts_utc",
    F.col("contact_ts_local") - F.expr(f"INTERVAL '{MARKET_UTC_OFFSET_HOURS}' HOURS"),
)
care_contacts = care_contacts.withColumn(
    "has_serving_site", F.col("serving_site_id").isNotNull()
)

# COMMAND ----------

# Step 9 - Write every table, comment it, and validate row counts (all
# tables keep bronze's row count except fm_alarms, which loses the ~0.5%
# deduped as a documented, audited removal).
EXPECTED_ROW_COUNTS: dict[str, int] = {
    "tt_tickets": 67,
    "chg_changes": 37,
    "chg_change_targets": 241,
    "fo_dispatches": 23,
    "care_contacts": 1_438,
}

results: list[tuple[str, int, int, str]] = []

write_delta_table(
    alarms_kept,
    catalog,
    "nih_silver",
    "fm_alarms",
    "Silver: deduped alarms (ne_id, probable_cause, specific_problem, "
    "event_time_utc), local/utc pairs, arrival_delay_min. See "
    "fm_alarms_duplicates for the removed rows.",
    cluster_by=["site_id", "event_time_local"],
)
write_delta_table(
    alarms_duplicates,
    catalog,
    "nih_silver",
    "fm_alarms_duplicates",
    "Silver audit: fm_alarms rows removed as duplicates, with kept_alarm_id "
    "pointing at the row that was kept (earliest received_time_utc).",
)
alarms_count = spark.table(f"`{catalog}`.`nih_silver`.`fm_alarms`").count()
duplicates_count = spark.table(f"`{catalog}`.`nih_silver`.`fm_alarms_duplicates`").count()
logger.info(
    "fm_alarms: kept=%d duplicates=%d bronze_total=%d",
    alarms_count,
    duplicates_count,
    alarms_count + duplicates_count,
)
results.append(
    (
        "fm_alarms(+duplicates)",
        1_198,
        alarms_count + duplicates_count,
        "OK" if alarms_count + duplicates_count == 1_198 else "MISMATCH",
    )
)

for table, df in (
    ("tt_tickets", tickets),
    ("chg_changes", changes),
    ("chg_change_targets", change_targets),
    ("fo_dispatches", dispatches),
    ("care_contacts", care_contacts),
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
# MAGIC `fm_alarms` is checked as `fm_alarms + fm_alarms_duplicates == 1,198`
# MAGIC (bronze total) since the dedup intentionally changes the kept count.

# COMMAND ----------

validate_row_counts(results)
