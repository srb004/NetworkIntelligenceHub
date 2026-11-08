# Databricks notebook source
# MAGIC %md
# MAGIC # 21 · Gold facts
# MAGIC
# MAGIC **Purpose:** Build every `fact_*` gold table: cell/site RAN KPIs
# MAGIC (recomputed from counters, dense grid + gap flag), link/ring transport
# MAGIC KPIs (ring loss weighted by traffic), alarms/changes/tickets/care/
# MAGIC dispatches joined to site/ring, and venue-proximate event context.
# MAGIC
# MAGIC **Inputs:** job/notebook widget `catalog`; every `nih_silver.*` table;
# MAGIC `nih_gold.{dim_site, dim_cell, topology_edges}` (20_gold_dimensions).
# MAGIC
# MAGIC **Outputs:** `nih_gold.{fact_cell_kpi_15m, fact_site_kpi_15m,
# MAGIC fact_transport_5m, fact_ring_transport_15m, fact_alarms, fact_changes,
# MAGIC fact_tickets, fact_care_contacts, fact_dispatches, fact_events_context}`.
# MAGIC
# MAGIC **Assumptions:** `11_silver_pm`, `12_silver_ops`, `13_silver_context`,
# MAGIC and `20_gold_dimensions` have already run this job.
# MAGIC
# MAGIC **How to rerun:** safe to rerun -- every table is overwritten.
# MAGIC
# MAGIC **Design notes (docs/05_data_plan.md / CLAUDE.md section 5):**
# MAGIC - `fact_cell_kpi_15m` and `fact_transport_5m` are dense grids (every
# MAGIC   expected cell x 15-min / link x 5-min interval has a row), so
# MAGIC   `is_gap` is a meaningful per-row flag rather than a silently missing
# MAGIC   row. Gap status comes from `nih_silver.pm_gaps` (11_silver_pm), not
# MAGIC   recomputed here.
# MAGIC - Rate KPIs (`rrc_setup_sr_pct`, `sess_drop_rate_pct`, `ho_sr_pct`) are
# MAGIC   recomputed from the underlying counters -- never trusted from the
# MAGIC   bronze/silver pct columns, and never averaged across a group without
# MAGIC   summing the counters first.
# MAGIC - `loss_pct`/`util_out_pct` in `pm_transport_5min` are already ratios in
# MAGIC   the source (no separate numerator/denominator counters exist to
# MAGIC   recompute them from), so `fact_transport_5m` carries them through.

# COMMAND ----------

# MAGIC %run ./_common

# COMMAND ----------

# MAGIC %run ./_transforms

# COMMAND ----------

dbutils.widgets.text("catalog", "dbx_migration_poc", "Unity Catalog catalog")
catalog = dbutils.widgets.get("catalog")

logger = configure_logging("nih.21_gold_facts")

# COMMAND ----------

# Step 1 - Constants. The grid boundaries MUST match 11_silver_pm.py's,
# since fact_cell_kpi_15m/fact_transport_5m's gap flags come from the
# pm_gaps table built over that same grid.
DATASET_START_LOCAL = "2026-10-03 00:00:00"
CELL_GRID_END_LOCAL = "2026-10-31 23:45:00"
LINK_GRID_END_LOCAL = "2026-10-31 23:55:00"

# Radius within which a site counts as "venue-proximate" for fact_events_context.
VENUE_RADIUS_KM = 3.0

dim_site = spark.table(f"`{catalog}`.`nih_gold`.`dim_site`")
dim_cell = spark.table(f"`{catalog}`.`nih_gold`.`dim_cell`")
topology_edges = spark.table(f"`{catalog}`.`nih_gold`.`topology_edges`")
pm_gaps = spark.table(f"`{catalog}`.`nih_silver`.`pm_gaps`")

# COMMAND ----------

# Step 2 - fact_cell_kpi_15m: dense cell x 15-min grid, left-joined to the
# actual PM data and to pm_gaps for the is_gap flag, with rate KPIs
# recomputed from counters.
cell_ids = spark.table(f"`{catalog}`.`nih_silver`.`inventory_cells`").select("cell_id")
cell_grid = expected_time_grid(
    spark, cell_ids, "cell_id", DATASET_START_LOCAL, CELL_GRID_END_LOCAL, 15
).join(dim_cell.select("cell_id", "site_id"), on="cell_id", how="left")

pm_cell = spark.table(f"`{catalog}`.`nih_silver`.`pm_cell_15min`").drop("site_id")
cell_gap_flags = pm_gaps.filter(F.col("entity_type") == "cell").select(
    F.col("entity_id").alias("cell_id"), "ts_local", F.lit(True).alias("is_gap")
)

fact_cell_kpi_15m = (
    cell_grid.join(pm_cell, on=["cell_id", "ts_local"], how="left")
    .join(cell_gap_flags, on=["cell_id", "ts_local"], how="left")
    .withColumn("is_gap", F.coalesce(F.col("is_gap"), F.lit(False)))
    .withColumn(
        "rrc_setup_sr_pct",
        F.when(F.col("rrc_conn_att") > 0, F.col("rrc_conn_succ") / F.col("rrc_conn_att") * 100.0),
    )
    .withColumn(
        "sess_drop_rate_pct",
        F.when(
            F.col("sess_rel_total") > 0,
            F.col("sess_rel_abnormal") / F.col("sess_rel_total") * 100.0,
        ),
    )
    .withColumn(
        "ho_sr_pct",
        F.when(F.col("ho_att") > 0, F.col("ho_succ") / F.col("ho_att") * 100.0),
    )
)

# COMMAND ----------

# Step 3 - fact_site_kpi_15m: aggregate fact_cell_kpi_15m up to site x 15-min.
# Rates: sum counters, then divide (sum_counters_then_ratio). Throughput and
# latency: weighted by DL volume and active users respectively, per
# docs/05_data_plan.md. gap: true if any underlying cell interval is a gap.
rrc_site = sum_counters_then_ratio(
    fact_cell_kpi_15m, ["site_id", "ts_local"], "rrc_conn_succ", "rrc_conn_att", "rrc_setup_sr_pct"
)
sess_site = sum_counters_then_ratio(
    fact_cell_kpi_15m,
    ["site_id", "ts_local"],
    "sess_rel_abnormal",
    "sess_rel_total",
    "sess_drop_rate_pct",
)
ho_site = sum_counters_then_ratio(
    fact_cell_kpi_15m, ["site_id", "ts_local"], "ho_succ", "ho_att", "ho_sr_pct"
)
thp_site = weighted_average(
    fact_cell_kpi_15m, ["site_id", "ts_local"], "dl_user_thp_mbps", "dl_volume_gb", "dl_user_thp_mbps"
)
latency_site = weighted_average(
    fact_cell_kpi_15m,
    ["site_id", "ts_local"],
    "user_plane_latency_ms",
    "avg_active_users",
    "user_plane_latency_ms",
)
other_site = fact_cell_kpi_15m.groupBy("site_id", "ts_local").agg(
    F.sum("dl_volume_gb").alias("dl_volume_gb"),
    F.avg("prb_util_dl_pct").alias("prb_util_dl_pct"),
    F.avg("avg_active_users").alias("avg_active_users"),
    (F.sum(F.col("is_gap").cast("int")) > 0).alias("is_gap"),
)

fact_site_kpi_15m = (
    rrc_site.join(sess_site, on=["site_id", "ts_local"])
    .join(ho_site, on=["site_id", "ts_local"])
    .join(thp_site, on=["site_id", "ts_local"])
    .join(latency_site, on=["site_id", "ts_local"])
    .join(other_site, on=["site_id", "ts_local"])
)

# COMMAND ----------

# Step 4 - fact_transport_5m: dense link x 5-min grid, measures carried
# through as-is (see header note on why no counter recompute applies here).
link_ids = spark.table(f"`{catalog}`.`nih_silver`.`inventory_transport_links`").select("link_id")
link_grid = expected_time_grid(
    spark, link_ids, "link_id", DATASET_START_LOCAL, LINK_GRID_END_LOCAL, 5
).join(topology_edges.select("link_id", "ring_id"), on="link_id", how="left")

pm_transport = spark.table(f"`{catalog}`.`nih_silver`.`pm_transport_5min`")
link_gap_flags = pm_gaps.filter(F.col("entity_type") == "link").select(
    F.col("entity_id").alias("link_id"), "ts_local", F.lit(True).alias("is_gap")
)

fact_transport_5m = (
    link_grid.join(pm_transport, on=["link_id", "ts_local"], how="left")
    .join(link_gap_flags, on=["link_id", "ts_local"], how="left")
    .withColumn("is_gap", F.coalesce(F.col("is_gap"), F.lit(False)))
)

# COMMAND ----------

# Step 5 - fact_ring_transport_15m: bucket actual (non-gap) 5-min transport
# rows into 15-min windows per ring. Ring loss is weighted by traffic
# (util_out_pct x shaped_rate_mbps, a proxy for Mbps actually carried).
pm_transport_ring = (
    pm_transport.join(
        topology_edges.select("link_id", "ring_id", "shaped_rate_mbps"), on="link_id", how="left"
    )
    .withColumn("ts_bucket_local", floor_to_interval(F.col("ts_local"), 15))
    .withColumn("traffic_weight", F.col("util_out_pct") * F.col("shaped_rate_mbps"))
)

ring_loss = weighted_average(
    pm_transport_ring, ["ring_id", "ts_bucket_local"], "loss_pct", "traffic_weight", "loss_pct"
).withColumnRenamed("ts_bucket_local", "ts_local")
ring_other = (
    pm_transport_ring.groupBy("ring_id", "ts_bucket_local")
    .agg(
        F.max("util_out_pct").alias("max_util_out_pct"),
        F.sum("out_queue_drops").alias("out_queue_drops"),
        F.sum("in_crc_errors").alias("in_crc_errors"),
    )
    .withColumnRenamed("ts_bucket_local", "ts_local")
)

fact_ring_transport_15m = ring_loss.join(ring_other, on=["ring_id", "ts_local"])

# COMMAND ----------

# Step 6 - fact_alarms: deduped silver alarms + ring_id (site_id already
# present on every alarm).
fact_alarms = spark.table(f"`{catalog}`.`nih_silver`.`fm_alarms`").join(
    dim_site.select("site_id", "ring_id"), on="site_id", how="left"
)

# COMMAND ----------

# Step 7 - fact_changes: change x target grain, site_id/ring_id already
# resolved in 12_silver_ops.
fact_changes = spark.table(f"`{catalog}`.`nih_silver`.`chg_change_targets`").join(
    spark.table(f"`{catalog}`.`nih_silver`.`chg_changes`"), on="change_id", how="inner"
)

# COMMAND ----------

# Step 8 - fact_tickets, fact_care_contacts, fact_dispatches: thin
# pass-throughs with ring_id joined on where a site is known.
fact_tickets = spark.table(f"`{catalog}`.`nih_silver`.`tt_tickets`").join(
    dim_site.select("site_id", "ring_id"), on="site_id", how="left"
)
fact_care_contacts = spark.table(f"`{catalog}`.`nih_silver`.`care_contacts`").join(
    dim_site.select(F.col("site_id").alias("serving_site_id"), "ring_id"),
    on="serving_site_id",
    how="left",
)
fact_dispatches = spark.table(f"`{catalog}`.`nih_silver`.`fo_dispatches`").join(
    dim_site.select("site_id", "ring_id"), on="site_id", how="left"
)

# COMMAND ----------

# Step 9 - fact_events_context: events x venue-proximate sites (haversine
# within VENUE_RADIUS_KM), plus any weather alert active during the event.
venues = spark.table(f"`{catalog}`.`nih_silver`.`ctx_venues`").select(
    "venue_id",
    "venue_name",
    "venue_type",
    "capacity",
    F.col("latitude").alias("venue_lat"),
    F.col("longitude").alias("venue_lon"),
)
events = spark.table(f"`{catalog}`.`nih_silver`.`ctx_events`")
sites_geo = dim_site.select(
    "site_id",
    "weather_zone",
    F.col("latitude").alias("site_lat"),
    F.col("longitude").alias("site_lon"),
    "ring_id",
)

events_with_venue = events.join(venues, on="venue_id", how="left")
proximate_sites = (
    events_with_venue.crossJoin(sites_geo)
    .withColumn(
        "distance_km",
        haversine_km(F.col("venue_lat"), F.col("venue_lon"), F.col("site_lat"), F.col("site_lon")),
    )
    .filter(F.col("distance_km") <= VENUE_RADIUS_KM)
)

# Any weather alert active in the event's local hour window, for the
# proximate site's weather zone.
weather = spark.table(f"`{catalog}`.`nih_silver`.`ctx_weather_hourly`").select(
    F.col("weather_zone").alias("_wx_zone"),
    F.col("ts_local").alias("_wx_ts"),
    F.col("active_alert").alias("_wx_alert"),
)
weather_joined = proximate_sites.join(
    weather,
    (proximate_sites.weather_zone == weather._wx_zone)
    & (weather._wx_ts >= F.date_trunc("hour", proximate_sites.start_local))
    & (weather._wx_ts <= F.date_trunc("hour", proximate_sites.end_local)),
    how="left",
)
weather_flags = weather_joined.groupBy("event_id", "site_id").agg(
    F.max(
        F.when(
            F.col("_wx_alert").isNotNull() & (F.trim(F.col("_wx_alert")) != ""),
            F.col("_wx_alert"),
        )
    ).alias("weather_alert_during_event")
)

fact_events_context = proximate_sites.drop("weather_zone").join(
    weather_flags, on=["event_id", "site_id"], how="left"
)

# COMMAND ----------

# Step 10 - Write every fact table.
write_delta_table(
    fact_cell_kpi_15m,
    catalog,
    "nih_gold",
    "fact_cell_kpi_15m",
    "Gold fact: cell x 15-min, dense grid, KPIs recomputed from counters, "
    "is_gap flag from nih_silver.pm_gaps.",
    cluster_by=["cell_id", "ts_local"],
)
write_delta_table(
    fact_site_kpi_15m,
    catalog,
    "nih_gold",
    "fact_site_kpi_15m",
    "Gold fact: site x 15-min. Rates = sum counters then divide; throughput "
    "weighted by DL volume; latency weighted by active users.",
    cluster_by=["site_id", "ts_local"],
)
write_delta_table(
    fact_transport_5m,
    catalog,
    "nih_gold",
    "fact_transport_5m",
    "Gold fact: link x 5-min, dense grid, is_gap flag from nih_silver.pm_gaps.",
    cluster_by=["link_id", "ts_local"],
)
write_delta_table(
    fact_ring_transport_15m,
    catalog,
    "nih_gold",
    "fact_ring_transport_15m",
    "Gold fact: ring x 15-min. loss_pct weighted by traffic "
    "(util_out_pct x shaped_rate_mbps); max util; summed queue drops/CRC.",
    cluster_by=["ring_id", "ts_local"],
)
write_delta_table(
    fact_alarms,
    catalog,
    "nih_gold",
    "fact_alarms",
    "Gold fact: deduped alarms with ring_id joined from dim_site.",
    cluster_by=["site_id", "event_time_local"],
)
write_delta_table(
    fact_changes,
    catalog,
    "nih_gold",
    "fact_changes",
    "Gold fact: change x target grain, site_id/ring_id resolved in silver.",
    cluster_by=["change_id"],
)
write_delta_table(
    fact_tickets,
    catalog,
    "nih_gold",
    "fact_tickets",
    "Gold fact: tickets with ring_id joined from dim_site.",
    cluster_by=["site_id", "created_ts_local"],
)
write_delta_table(
    fact_care_contacts,
    catalog,
    "nih_gold",
    "fact_care_contacts",
    "Gold fact: care contacts with ring_id joined from dim_site (null for "
    "the ~15% with no serving site).",
    cluster_by=["serving_site_id", "contact_ts_local"],
)
write_delta_table(
    fact_dispatches,
    catalog,
    "nih_gold",
    "fact_dispatches",
    "Gold fact: field dispatches with ring_id joined from dim_site.",
    cluster_by=["site_id", "dispatched_ts_local"],
)
write_delta_table(
    fact_events_context,
    catalog,
    "nih_gold",
    "fact_events_context",
    f"Gold fact: event x venue-proximate site (haversine <= {VENUE_RADIUS_KM} km), "
    "with any weather alert active during the event's local hour window.",
    cluster_by=["event_id", "site_id"],
)

for table in (
    "fact_cell_kpi_15m",
    "fact_site_kpi_15m",
    "fact_transport_5m",
    "fact_ring_transport_15m",
    "fact_alarms",
    "fact_changes",
    "fact_tickets",
    "fact_care_contacts",
    "fact_dispatches",
    "fact_events_context",
):
    count = spark.table(f"`{catalog}`.`nih_gold`.`{table}`").count()
    logger.info("wrote %s: %d rows", table, count)
