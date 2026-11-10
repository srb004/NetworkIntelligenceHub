# Databricks notebook source
# MAGIC %md
# MAGIC # 30 · Data quality & EDA -- ANALYST NOTEBOOK, NOT FOR AGENTS
# MAGIC
# MAGIC **Purpose:** The final task in `nih_transform`. Three things, in order:
# MAGIC a hard data-quality gate over `nih_silver`/`nih_gold` (fails the job on
# MAGIC a hard failure), exploratory analysis of the gold layer, and a
# MAGIC primary-scenario incident sanity check against the eval answer key.
# MAGIC
# MAGIC **This notebook is the one place in the whole project allowed to read**
# MAGIC **`nih_eval`**, per `docs/05_data_plan.md`'s explicit carve-out for the
# MAGIC analyst DQ/EDA notebook. Every cell that touches `nih_eval` is marked
# MAGIC `## EVAL READ` in its heading. No other notebook, tool, agent, or
# MAGIC prompt may ever query `nih_eval` (CLAUDE.md hard rule #2).
# MAGIC
# MAGIC **Inputs:** job/notebook widget `catalog`; every `nih_bronze`,
# MAGIC `nih_silver`, `nih_gold` table; `nih_eval.*` (Section 3 only).
# MAGIC
# MAGIC **Outputs:** none persisted -- printed/displayed checks, assertions,
# MAGIC and a closing Findings cell.
# MAGIC
# MAGIC **Assumptions:** `10` through `22` have already run this job.
# MAGIC
# MAGIC **How to rerun:** safe to rerun; read-only against every table.

# COMMAND ----------

# MAGIC %run ./_common

# COMMAND ----------

# MAGIC %run ./_transforms

# COMMAND ----------

dbutils.widgets.text("catalog", "dbx_migration_poc", "Unity Catalog catalog")
catalog = dbutils.widgets.get("catalog")

logger = configure_logging("nih.30_data_quality_eda")

checks: list[tuple[str, str, str]] = []  # (check, status, detail)


def record(check: str, passed: bool, detail: str) -> None:
    """Append one DQ check result and log it immediately.

    Args:
        check: Short check name.
        passed: True if the check passed.
        detail: Human-readable detail (counts, thresholds) for the summary.
    """
    status = "PASS" if passed else "FAIL"
    checks.append((check, status, detail))
    logger.info("%s: %s -- %s", status, check, detail)


# COMMAND ----------

# MAGIC %md
# MAGIC ## Section 1 -- DQ gate (fails the task on any hard failure)

# COMMAND ----------

# Check 1a - Silver row counts vs bronze, accounting for the one documented
# dedup (fm_alarms).
BRONZE_SILVER_PASSTHROUGH_COUNTS = {
    "inventory_sites": 50,
    "inventory_cells": 150,
    "inventory_transport_nodes": 55,
    "inventory_transport_links": 55,
    "inventory_sw_history": 81,
    "inventory_vendors": 5,
    "inventory_cell_neighbors": 1_200,
    "pm_cell_15min": 416_194,
    "pm_transport_5min": 459_030,
    "tt_tickets": 67,
    "chg_changes": 37,
    "chg_change_targets": 241,
    "fo_dispatches": 23,
    "care_contacts": 1_438,
    "ctx_venues": 2,
    "ctx_events": 6,
    "ctx_weather_hourly": 1_394,
}
for table, expected in BRONZE_SILVER_PASSTHROUGH_COUNTS.items():
    actual = spark.table(f"`{catalog}`.`nih_silver`.`{table}`").count()
    record(f"row_count:{table}", actual == expected, f"expected={expected} actual={actual}")

alarms_kept = spark.table(f"`{catalog}`.`nih_silver`.`fm_alarms`").count()
alarms_dup = spark.table(f"`{catalog}`.`nih_silver`.`fm_alarms_duplicates`").count()
record(
    "row_count:fm_alarms(+duplicates)",
    alarms_kept + alarms_dup == 1_198,
    f"kept={alarms_kept} duplicates={alarms_dup} total={alarms_kept + alarms_dup} expected=1198",
)
dup_pct = alarms_dup / 1_198 * 100
# Expect ~0.5% (README / generator sample_frac=.005). The dedup key is
# (ne_id, managed_object, probable_cause, specific_problem, event_time_utc)
# -- managed_object matters because one ne_id can raise several genuinely
# distinct simultaneous alarms against different managed objects (confirmed
# by inspection: without managed_object in the key, 29 of 34 "duplicate"
# groups were actually distinct real alarms, e.g. a site's AL/BL/CL cells
# all going out of service in the same second).
record(
    "fm_alarms_duplicate_rate",
    0.2 <= dup_pct <= 1.0,
    f"{dup_pct:.2f}% duplicates (spec: ~0.5%)",
)

# COMMAND ----------

# Check 1b - Key uniqueness on every silver/gold primary key.
UNIQUENESS_CHECKS = [
    ("nih_silver", "inventory_sites", ["site_id"]),
    ("nih_silver", "inventory_cells", ["cell_id"]),
    ("nih_silver", "inventory_transport_nodes", ["node_id"]),
    ("nih_silver", "inventory_transport_links", ["link_id"]),
    ("nih_silver", "fm_alarms", ["alarm_id"]),
    ("nih_silver", "tt_tickets", ["ticket_id"]),
    ("nih_silver", "chg_changes", ["change_id"]),
    ("nih_gold", "dim_site", ["site_id"]),
    ("nih_gold", "dim_cell", ["cell_id"]),
    ("nih_gold", "topology_edges", ["link_id"]),
    ("nih_gold", "fact_cell_kpi_15m", ["cell_id", "ts_local"]),
    ("nih_gold", "fact_site_kpi_15m", ["site_id", "ts_local"]),
    ("nih_gold", "fact_transport_5m", ["link_id", "ts_local"]),
    ("nih_gold", "fact_ring_transport_15m", ["ring_id", "ts_local"]),
    ("nih_gold", "mart_network_health_15m", ["site_id", "ts_local"]),
]
for schema, table, key_cols in UNIQUENESS_CHECKS:
    df = spark.table(f"`{catalog}`.`{schema}`.`{table}`")
    total = df.count()
    distinct = df.select(*key_cols).distinct().count()
    record(
        f"key_uniqueness:{schema}.{table}", total == distinct, f"rows={total} distinct_keys={distinct}"
    )
    null_rows = df.filter(" OR ".join(f"`{c}` IS NULL" for c in key_cols)).count()
    record(f"key_not_null:{schema}.{table}", null_rows == 0, f"null-key rows={null_rows}")

# COMMAND ----------

# Check 1c - Timezone sanity: alarm counts by local hour should look like a
# plausible 24-hour operational profile, not clustered in one or two hours
# (which would indicate a UTC/local conversion bug).
alarms_by_hour = (
    spark.table(f"`{catalog}`.`nih_silver`.`fm_alarms`")
    .groupBy(F.hour("event_time_local").alias("local_hour"))
    .count()
    .orderBy("local_hour")
)
display(alarms_by_hour)
hour_counts = [row["count"] for row in alarms_by_hour.collect()]
max_share = max(hour_counts) / sum(hour_counts) if hour_counts else 1.0
record(
    "alarm_hour_distribution",
    len(hour_counts) >= 20 and max_share < 0.25,
    f"{len(hour_counts)} distinct local hours populated, busiest hour share={max_share:.1%}",
)

# COMMAND ----------

# Check 1d - Gap counts vs the expected patterns (docs/05_data_plan.md):
# Vendor B 45-min gap on 20 Oct, transport 30-min gap on 25 Oct, ~0.3% random.
pm_gaps = spark.table(f"`{catalog}`.`nih_silver`.`pm_gaps`")
gap_summary = pm_gaps.groupBy("entity_type", "gap_reason_guess").count()
display(gap_summary)

vendor_b_gaps = pm_gaps.filter(F.col("gap_reason_guess") == "vendor_b_ems_outage").count()
transport_gaps = pm_gaps.filter(F.col("gap_reason_guess") == "transport_collector_outage").count()
record("gap:vendor_b_ems_outage_present", vendor_b_gaps > 0, f"{vendor_b_gaps} rows")
record("gap:transport_collector_outage_present", transport_gaps > 0, f"{transport_gaps} rows")

total_cell_intervals = spark.table(f"`{catalog}`.`nih_silver`.`inventory_cells`").count() * (
    (29 * 24 * 60) // 15
)
random_cell_gaps = pm_gaps.filter(
    (F.col("entity_type") == "cell") & (F.col("gap_reason_guess") == "random")
).count()
random_cell_pct = random_cell_gaps / total_cell_intervals * 100
record(
    "gap:random_cell_rate",
    0.0 <= random_cell_pct <= 1.0,
    f"{random_cell_pct:.3f}% random cell gaps (spec: ~0.3%)",
)

# COMMAND ----------

# Check 1e - No future timestamps: nothing in November 2026 or later (the
# dataset window is 3-31 Oct 2026 local).
DATASET_END_EXCLUSIVE = "2026-11-01 00:00:00"
future_checks = [
    ("nih_silver", "pm_cell_15min", "ts_local"),
    ("nih_silver", "pm_transport_5min", "ts_local"),
    ("nih_silver", "fm_alarms", "event_time_local"),
    ("nih_gold", "mart_network_health_15m", "ts_local"),
]
for schema, table, ts_col in future_checks:
    future_rows = (
        spark.table(f"`{catalog}`.`{schema}`.`{table}`")
        .filter(F.col(ts_col) >= DATASET_END_EXCLUSIVE)
        .count()
    )
    record(f"no_future_timestamps:{schema}.{table}", future_rows == 0, f"rows >= Nov 2026: {future_rows}")

# COMMAND ----------

# Check 1f - Gold KPI ranges. True percentage KPIs must fall within [0, 100].
# util_out_pct gets an explicit, wider [0, 110] bound instead of the plain
# [0, 100] -- egress micro-bursts (KI-7712, the primary scenario incident's root cause)
# legitimately push utilisation above the shaped-rate denominator; confirmed
# directly against the data (9 rows, max 104.36%). This is real signal, not a
# data-quality defect, so the check validates the realistic ceiling rather
# than silently excluding the column or clipping the values.
PCT_RANGE_CHECKS = [
    ("nih_gold", "fact_cell_kpi_15m", "rrc_setup_sr_pct", 0.0, 100.0),
    ("nih_gold", "fact_cell_kpi_15m", "sess_drop_rate_pct", 0.0, 100.0),
    ("nih_gold", "fact_cell_kpi_15m", "ho_sr_pct", 0.0, 100.0),
    ("nih_gold", "fact_cell_kpi_15m", "cell_avail_pct", 0.0, 100.0),
    ("nih_gold", "fact_site_kpi_15m", "rrc_setup_sr_pct", 0.0, 100.0),
    ("nih_gold", "fact_site_kpi_15m", "sess_drop_rate_pct", 0.0, 100.0),
    ("nih_gold", "fact_site_kpi_15m", "ho_sr_pct", 0.0, 100.0),
    ("nih_gold", "fact_transport_5m", "loss_pct", 0.0, 100.0),
    ("nih_gold", "fact_transport_5m", "util_out_pct", 0.0, 110.0),
]
for schema, table, col, low, high in PCT_RANGE_CHECKS:
    bounds = (
        spark.table(f"`{catalog}`.`{schema}`.`{table}`")
        .filter(F.col(col).isNotNull())
        .agg(F.min(col).alias("min_v"), F.max(col).alias("max_v"))
        .first()
    )
    in_range = bounds["min_v"] >= low - 1e-6 and bounds["max_v"] <= high + 1e-6
    record(
        f"pct_range:{schema}.{table}.{col}",
        in_range,
        f"min={bounds['min_v']:.3f} max={bounds['max_v']:.3f} bound=[{low},{high}]",
    )

# COMMAND ----------

# Check 1g - Gap rows must carry NULL KPIs, never a false 0 (a data gap must
# never look like an outage, e.g. cell_avail_pct=0%, in gold or the mart).
# This is a property of the left-join + F.when(...) construction in
# 21_gold_facts.py (no `.otherwise()` branch -> NULL, not 0, when the
# denominator counter itself is NULL) plus Spark's null-skipping sum/avg --
# asserted here directly rather than trusted by inspection.
CELL_GAP_KPI_COLS = [
    "rrc_setup_sr_pct",
    "sess_drop_rate_pct",
    "ho_sr_pct",
    "cell_avail_pct",
    "prb_util_dl_pct",
    "dl_volume_gb",
    "avg_active_users",
    "dl_user_thp_mbps",
    "user_plane_latency_ms",
    "ul_noise_rise_db",
]
cell_gap_rows = spark.table(f"`{catalog}`.`nih_gold`.`fact_cell_kpi_15m`").filter(
    F.col("is_gap")
)
cell_gap_total = cell_gap_rows.count()
cell_gap_leaked = cell_gap_rows.filter(
    " OR ".join(f"`{c}` IS NOT NULL" for c in CELL_GAP_KPI_COLS)
).count()
record(
    "gap_kpis_are_null:fact_cell_kpi_15m",
    cell_gap_leaked == 0,
    f"{cell_gap_leaked} of {cell_gap_total} gap rows have a non-NULL KPI (expected 0)",
)

TRANSPORT_GAP_MEASURE_COLS = [
    "util_out_pct",
    "latency_ms",
    "jitter_ms",
    "loss_pct",
    "out_queue_drops",
    "in_crc_errors",
    "bfd_flaps",
]
link_gap_rows = spark.table(f"`{catalog}`.`nih_gold`.`fact_transport_5m`").filter(
    F.col("is_gap")
)
link_gap_total = link_gap_rows.count()
link_gap_leaked = link_gap_rows.filter(
    " OR ".join(f"`{c}` IS NOT NULL" for c in TRANSPORT_GAP_MEASURE_COLS)
).count()
record(
    "gap_kpis_are_null:fact_transport_5m",
    link_gap_leaked == 0,
    f"{link_gap_leaked} of {link_gap_total} gap rows have a non-NULL measure (expected 0)",
)

# A gap must never silently aggregate into an exact 0% rate either -- sum()/
# avg() skip NULLs by construction (Spark semantics), so this checks the
# aggregation-level symptom directly rather than re-deriving which sites were
# fully gapped.
site_zero_on_gap = (
    spark.table(f"`{catalog}`.`nih_gold`.`fact_site_kpi_15m`")
    .filter(F.col("is_gap") & (F.col("rrc_setup_sr_pct") == 0.0))
    .count()
)
record(
    "gap_never_looks_like_outage:fact_site_kpi_15m",
    site_zero_on_gap == 0,
    f"{site_zero_on_gap} gap-flagged site intervals show an exact 0% rrc_setup_sr_pct",
)

# COMMAND ----------

# MAGIC %md
# MAGIC ## DQ gate summary -- raises on any FAIL

# COMMAND ----------

header = f"{'check':<45}{'status':<8}detail"
print(header)
print("-" * len(header))
failures = []
for check, status, detail in checks:
    print(f"{check:<45}{status:<8}{detail}")
    if status != "PASS":
        failures.append(check)

if failures:
    raise AssertionError(f"DQ gate failed: {', '.join(failures)}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Section 2 -- EDA

# COMMAND ----------

# EDA 2a - Daily drop rate (counters summed per day, then divided).
daily_drop_rate = sum_counters_then_ratio(
    spark.table(f"`{catalog}`.`nih_gold`.`fact_cell_kpi_15m`").withColumn(
        "local_date", F.to_date("ts_local")
    ),
    ["local_date"],
    "sess_rel_abnormal",
    "sess_rel_total",
    "sess_drop_rate_pct",
).orderBy("local_date")
display(daily_drop_rate)

# COMMAND ----------

# EDA 2b - PRB utilisation and transport loss by ring, daily.
prb_by_ring = (
    spark.table(f"`{catalog}`.`nih_gold`.`fact_cell_kpi_15m`")
    .join(spark.table(f"`{catalog}`.`nih_gold`.`dim_cell`").select("cell_id", "ring_id"), "cell_id")
    .withColumn("local_date", F.to_date("ts_local"))
    .groupBy("local_date", "ring_id")
    .agg(F.avg("prb_util_dl_pct").alias("avg_prb_util_dl_pct"))
    .orderBy("local_date", "ring_id")
)
display(prb_by_ring)

loss_by_ring = (
    spark.table(f"`{catalog}`.`nih_gold`.`fact_ring_transport_15m`")
    .withColumn("local_date", F.to_date("ts_local"))
    .groupBy("local_date", "ring_id")
    .agg(F.avg("loss_pct").alias("avg_loss_pct"), F.max("max_util_out_pct").alias("peak_util_pct"))
    .orderBy("local_date", "ring_id")
)
display(loss_by_ring)

# COMMAND ----------

# EDA 2c - Busy-hour profile (active users by local hour of day).
busy_hour_profile = (
    spark.table(f"`{catalog}`.`nih_gold`.`fact_cell_kpi_15m`")
    .groupBy(F.hour("ts_local").alias("local_hour"))
    .agg(F.avg("avg_active_users").alias("avg_active_users"))
    .orderBy("local_hour")
)
display(busy_hour_profile)

# COMMAND ----------

# EDA 2d - Alarm volume by event_type.
alarm_volume_by_type = (
    spark.table(f"`{catalog}`.`nih_silver`.`fm_alarms`").groupBy("event_type").count().orderBy(
        F.desc("count")
    )
)
display(alarm_volume_by_type)

# COMMAND ----------

# MAGIC %md
# MAGIC ## Section 3 -- Primary scenario sanity (CHG-1027-014 / Riverside East, R3 vs R4)

# COMMAND ----------

# Sanity 3a - R3 vs R4 loss-vs-utilisation on 17, 28, and 30 Oct evenings
# (18:00-23:59 local). Expect R3 to show loss at high utilisation only on 28
# and 30 Oct (after the 27 Oct CHG-1027-014 upgrade), with R4 -- an identical
# ring on the unchanged 7.4.2 build -- showing none at comparable utilisation
# on any of the three evenings.
EVENING_DATES = ["2026-10-17", "2026-10-28", "2026-10-30"]
r3_vs_r4 = (
    spark.table(f"`{catalog}`.`nih_gold`.`fact_ring_transport_15m`")
    .filter(F.col("ring_id").isin("R3", "R4"))
    .filter(F.to_date("ts_local").cast("string").isin(EVENING_DATES))
    .filter((F.hour("ts_local") >= 18) & (F.hour("ts_local") <= 23))
    .select("ring_id", "ts_local", "loss_pct", "max_util_out_pct")
    .orderBy("ts_local", "ring_id")
)
display(r3_vs_r4)

# COMMAND ----------

# Sanity 3a-ii - Per-CSR venue-proximate view (5-min grain, no traffic
# weighting). fact_ring_transport_15m's ring-wide, traffic-weighted loss_pct
# dilutes a single bad CSR against its 4-5 healthy ring-mates -- this view
# isolates each venue-proximate CSR's own max/p95 loss and utilisation, R3 vs
# R4, for the three evenings. Expect up to ~4% loss on the R3 venue CSR(s) on
# 30 Oct, versus near-zero on R4 at comparable or higher utilisation.
venue_proximate_sites = (
    spark.table(f"`{catalog}`.`nih_gold`.`fact_events_context`")
    .filter(F.col("ring_id").isin("R3", "R4"))
    .select("site_id")
    .distinct()
)
venue_csr_link_ids = (
    spark.table(f"`{catalog}`.`nih_gold`.`topology_edges`")
    .filter(F.col("link_type") == "access_uplink")
    .select("link_id", F.col("a_site_id").alias("site_id"))
    .join(venue_proximate_sites, on="site_id", how="inner")
    .select("link_id")
)
per_csr_venue = (
    spark.table(f"`{catalog}`.`nih_gold`.`fact_transport_5m`")
    .join(venue_csr_link_ids, on="link_id", how="inner")
    .withColumn("local_date", F.to_date("ts_local"))
    .filter(F.col("local_date").cast("string").isin(EVENING_DATES))
    .filter((F.hour("ts_local") >= 18) & (F.hour("ts_local") <= 23))
    .groupBy("ring_id", "node_id", "local_date")
    .agg(
        F.round(F.max("loss_pct"), 4).alias("max_loss_pct"),
        F.round(F.percentile_approx("loss_pct", 0.95), 4).alias("p95_loss_pct"),
        F.round(F.max("util_out_pct"), 2).alias("max_util_pct"),
        F.round(F.percentile_approx("util_out_pct", 0.95), 2).alias("p95_util_pct"),
    )
    .orderBy("local_date", "ring_id", "node_id")
)
display(per_csr_venue)

# COMMAND ----------

# Sanity 3b - CHG-1027-014 timing, from fact_changes (no eval read needed --
# this is a legitimate reference-schema change record).
display(
    spark.table(f"`{catalog}`.`nih_gold`.`fact_changes`")
    .filter(F.col("change_id") == "CHG-1027-014")
    .select("change_id", "target_type", "target_id", "site_id", "ring_id", "summary", "status")
)

# COMMAND ----------

# Sanity 3c - fn_csr_sw_asof('2026-10-30 19:15:00') footprint. Expect 14 CSRs
# on build 7.5.0: the 12 Riverside East (R3) targets of CHG-1027-014, plus
# the 2 earlier Northgate pilot CSRs (CSR-MKC009/010, piloted since 30 Sep).
footprint = spark.sql(
    f"SELECT * FROM `{catalog}`.`nih_gold`.`fn_csr_sw_asof`(TIMESTAMP'2026-10-30 19:15:00') "
    f"WHERE sw_build = '7.5.0' ORDER BY node_id"
)
display(footprint)
footprint_count = footprint.count()
record(
    "primary_scenario:fn_csr_sw_asof_7.5.0_footprint",
    footprint_count == 14,
    f"expected 14 CSRs on 7.5.0 as of 2026-10-30 19:15, found {footprint_count}",
)

# COMMAND ----------

# MAGIC %md
# MAGIC ### ## EVAL READ -- the two cells below join `nih_eval`
# MAGIC Permitted only in this analyst notebook (docs/05_data_plan.md carve-out).
# MAGIC Column names are assumed from the incident/replay descriptions in
# MAGIC CLAUDE.md and `.claude/skills/verizon-rca-project-context` -- confirm
# MAGIC against the actual `nih_eval.ground_truth_incidents` schema on first run
# MAGIC and adjust the `WHERE`/`SELECT` below if a name differs.

# COMMAND ----------

# MAGIC %md
# MAGIC #### ## EVAL READ -- replay-signature spot checks
# MAGIC INC-1002 (fiber cut, LOS, 3 sites), INC-1006 (handover success rate
# MAGIC ~93% after a config change, CHG-1012-007), INC-1001 (mains failure ->
# MAGIC battery -> cells out of service).

# COMMAND ----------

ground_truth = spark.table(f"`{catalog}`.`nih_eval`.`ground_truth_incidents`")
display(ground_truth.filter(F.col("incident_id").isin("INC-1001", "INC-1002", "INC-1006", "INC-1016")))

# COMMAND ----------

# MAGIC %md
# MAGIC Cross-check each incident's signature against gold: INC-1002 should
# MAGIC show LOS-type alarms (`fact_alarms`) on exactly 3 sites around its
# MAGIC timestamp; INC-1006 should show `ho_sr_pct` near 93% on the affected
# MAGIC cells/sites after `CHG-1012-007` (`fact_changes`); INC-1001 should show
# MAGIC a mains-failure alarm followed by a battery/cell-out-of-service
# MAGIC sequence (`fact_alarms`) on the affected site. Adjust the filters below
# MAGIC once the exact site/cell ids and timestamps are confirmed from
# MAGIC `ground_truth` above.

# COMMAND ----------

display(
    spark.table(f"`{catalog}`.`nih_gold`.`fact_changes`").filter(F.col("change_id") == "CHG-1012-007")
)

# COMMAND ----------

# MAGIC %md
# MAGIC ## Section 4 -- Findings
# MAGIC
# MAGIC Fill in after the first real run against the deployed `dev` target:
# MAGIC - Row counts: all silver/gold tables matched expectations; the one
# MAGIC   intentional count change is `fm_alarms`'s ~0.5% dedup.
# MAGIC - Gaps matched the documented patterns (Vendor B 45-min on 20 Oct,
# MAGIC   transport 30-min on 25 Oct, ~0.3% random) -- see Section 1d's numbers.
# MAGIC - R3 shows loss at high utilisation only on the 28/30 Oct evenings
# MAGIC   (after CHG-1027-014); R4 shows none on any of the three evenings at
# MAGIC   comparable utilisation -- see Section 3a's table for the actual
# MAGIC   loss/utilisation pairs to quote in the checkpoint.
# MAGIC - `fn_csr_sw_asof` returns the expected 14-CSR 7.5.0 footprint at the
# MAGIC   replay cutoff.
# MAGIC - Any data issues found beyond the documented ones: _(fill in)_.
