# Databricks notebook source
# MAGIC %md
# MAGIC # 22 · Gold mart
# MAGIC
# MAGIC **Purpose:** Build `mart_network_health_15m` -- the single site x 15-min
# MAGIC wide table that the Overview page and Power BI (M7/M8) read from, so
# MAGIC they don't each have to re-derive the same joins across ten fact tables.
# MAGIC
# MAGIC **Inputs:** job/notebook widget `catalog`; `nih_gold.{fact_site_kpi_15m,
# MAGIC fact_transport_5m, fact_alarms, fact_tickets, fact_care_contacts,
# MAGIC fact_events_context, dim_site, topology_edges}`;
# MAGIC `nih_silver.ctx_weather_hourly`.
# MAGIC
# MAGIC **Outputs:** `nih_gold.mart_network_health_15m`.
# MAGIC
# MAGIC **Assumptions:** `20_gold_dimensions` and `21_gold_facts` have already
# MAGIC run this job.
# MAGIC
# MAGIC **How to rerun:** safe to rerun -- the table is overwritten.
# MAGIC
# MAGIC **Design note:** `fact_site_kpi_15m` is already a dense site x 15-min
# MAGIC grid (every site has >=1 cell, so aggregating the dense
# MAGIC `fact_cell_kpi_15m` grid up to site level stays dense) -- it is the
# MAGIC backbone every other signal (alarms, tickets, care, events, weather,
# MAGIC CSR uplink) is left-joined onto, each matched by time-window overlap
# MAGIC with the 15-min interval `[ts_local, ts_local + 15 min)`.

# COMMAND ----------

# MAGIC %run ./_common

# COMMAND ----------

# MAGIC %run ./_transforms

# COMMAND ----------

dbutils.widgets.text("catalog", "dbx_migration_poc", "Unity Catalog catalog")
catalog = dbutils.widgets.get("catalog")

logger = configure_logging("nih.22_gold_mart")

# Confirmed alarm severities present in the data (X.733-style): critical,
# major, minor, warning. alarm_count_total covers any value, including ones
# not individually broken out, so no alarm is silently dropped from the mart.
ALARM_SEVERITIES = ["critical", "major", "minor", "warning"]

# COMMAND ----------

# Step 1 - Backbone: site x 15-min grid with its own interval bound, for the
# overlap joins below.
dim_site = spark.table(f"`{catalog}`.`nih_gold`.`dim_site`")
topology_edges = spark.table(f"`{catalog}`.`nih_gold`.`topology_edges`")

base = (
    spark.table(f"`{catalog}`.`nih_gold`.`fact_site_kpi_15m`")
    .withColumnRenamed("is_gap", "site_kpi_gap")
    .withColumn("interval_end_local", F.col("ts_local") + F.expr("INTERVAL 15 MINUTES"))
)

# COMMAND ----------

# Step 2 - CSR uplink util/loss/queue-drops, bucketed from 5-min transport to
# 15-min, for each site's own access-uplink link (one CSR per site).
csr_links = topology_edges.filter(F.col("link_type") == "access_uplink").select(
    "link_id", F.col("a_site_id").alias("site_id")
)
csr_uplink = (
    spark.table(f"`{catalog}`.`nih_gold`.`fact_transport_5m`")
    .join(csr_links, on="link_id", how="inner")
    .withColumn("ts_local", floor_to_interval(F.col("ts_local"), 15))
    .groupBy("site_id", "ts_local")
    .agg(
        F.avg("util_out_pct").alias("csr_uplink_util_pct"),
        F.avg("loss_pct").alias("csr_uplink_loss_pct"),
        F.sum("out_queue_drops").alias("csr_uplink_queue_drops"),
        (F.sum(F.col("is_gap").cast("int")) > 0).alias("csr_uplink_gap"),
    )
)

# COMMAND ----------

# Step 3 - Active alarm counts by severity: an alarm is "active" during an
# interval if it was raised before the interval ends and either not yet
# cleared, or cleared at/after the interval start.
NEVER_CLEARED = F.lit("9999-12-31 00:00:00").cast("timestamp")
alarms = spark.table(f"`{catalog}`.`nih_gold`.`fact_alarms`").select(
    F.col("site_id").alias("_al_site"),
    F.col("event_time_local").alias("_al_event"),
    F.col("cleared_time_local").alias("_al_cleared"),
    F.col("perceived_severity").alias("_al_sev"),
)
alarm_join = base.select("site_id", "ts_local", "interval_end_local").join(
    alarms,
    (F.col("site_id") == F.col("_al_site"))
    & (F.col("_al_event") < F.col("interval_end_local"))
    & (F.coalesce(F.col("_al_cleared"), NEVER_CLEARED) >= F.col("ts_local")),
    how="left",
)
alarm_counts = alarm_join.groupBy("site_id", "ts_local").agg(
    *[
        F.sum(F.when(F.col("_al_sev") == sev, 1).otherwise(0)).alias(f"alarm_count_{sev}")
        for sev in ALARM_SEVERITIES
    ],
    F.sum(F.when(F.col("_al_sev").isNotNull(), 1).otherwise(0)).alias("alarm_count_total"),
)

# COMMAND ----------

# Step 4 - Open ticket count: created before the interval ends, not yet
# closed (or closed at/after the interval start).
tickets = spark.table(f"`{catalog}`.`nih_gold`.`fact_tickets`").select(
    F.col("site_id").alias("_tk_site"),
    F.col("created_ts_local").alias("_tk_created"),
    F.col("closed_ts_local").alias("_tk_closed"),
)
ticket_join = base.select("site_id", "ts_local", "interval_end_local").join(
    tickets,
    (F.col("site_id") == F.col("_tk_site"))
    & (F.col("_tk_created") < F.col("interval_end_local"))
    & (F.coalesce(F.col("_tk_closed"), NEVER_CLEARED) >= F.col("ts_local")),
    how="left",
)
ticket_counts = ticket_join.groupBy("site_id", "ts_local").agg(
    F.sum(F.when(F.col("_tk_created").isNotNull(), 1).otherwise(0)).alias("open_ticket_count")
)

# COMMAND ----------

# Step 5 - Care contact count: contacts landing inside the interval.
care_contacts = spark.table(f"`{catalog}`.`nih_gold`.`fact_care_contacts`").select(
    F.col("serving_site_id").alias("_cc_site"), F.col("contact_ts_local").alias("_cc_ts")
)
care_join = base.select("site_id", "ts_local", "interval_end_local").join(
    care_contacts,
    (F.col("site_id") == F.col("_cc_site"))
    & (F.col("_cc_ts") >= F.col("ts_local"))
    & (F.col("_cc_ts") < F.col("interval_end_local")),
    how="left",
)
care_counts = care_join.groupBy("site_id", "ts_local").agg(
    F.sum(F.when(F.col("_cc_ts").isNotNull(), 1).otherwise(0)).alias("care_contact_count")
)

# COMMAND ----------

# Step 6 - Event-in-progress flag: any venue-proximate event overlapping the
# interval.
events = spark.table(f"`{catalog}`.`nih_gold`.`fact_events_context`").select(
    F.col("site_id").alias("_ev_site"),
    F.col("start_local").alias("_ev_start"),
    F.col("end_local").alias("_ev_end"),
)
event_join = base.select("site_id", "ts_local", "interval_end_local").join(
    events,
    (F.col("site_id") == F.col("_ev_site"))
    & (F.col("_ev_start") < F.col("interval_end_local"))
    & (F.col("_ev_end") > F.col("ts_local")),
    how="left",
)
event_flags = event_join.groupBy("site_id", "ts_local").agg(
    (F.sum(F.when(F.col("_ev_start").isNotNull(), 1).otherwise(0)) > 0).alias("event_in_progress")
)

# COMMAND ----------

# Step 7 - Weather alert: ctx_weather_hourly is zone x hour grain, so match
# the interval's own hour against the site's weather_zone -- a plain equi
# join (one weather row per zone/hour), not an overlap join.
weather = spark.table(f"`{catalog}`.`nih_silver`.`ctx_weather_hourly`").select(
    F.col("weather_zone").alias("_wx_zone"),
    F.col("ts_local").alias("_wx_ts"),
    F.col("active_alert").alias("_wx_alert"),
)
base_with_zone = base.join(
    dim_site.select("site_id", "weather_zone"), on="site_id", how="left"
).withColumn("ts_hour_local", F.date_trunc("hour", F.col("ts_local")))
weather_flags = (
    base_with_zone.join(
        weather,
        (F.col("weather_zone") == F.col("_wx_zone")) & (F.col("ts_hour_local") == F.col("_wx_ts")),
        how="left",
    )
    .withColumn(
        "weather_alert",
        F.when(F.col("_wx_alert").isNotNull() & (F.trim(F.col("_wx_alert")) != ""), F.col("_wx_alert")),
    )
    .select("site_id", "ts_local", "weather_alert")
)

# COMMAND ----------

# Step 8 - Assemble the wide mart.
mart_network_health_15m = (
    base.join(csr_uplink, on=["site_id", "ts_local"], how="left")
    .join(alarm_counts, on=["site_id", "ts_local"], how="left")
    .join(ticket_counts, on=["site_id", "ts_local"], how="left")
    .join(care_counts, on=["site_id", "ts_local"], how="left")
    .join(event_flags, on=["site_id", "ts_local"], how="left")
    .join(weather_flags, on=["site_id", "ts_local"], how="left")
    .join(
        dim_site.select("site_id", "ring_id", "latitude", "longitude"), on="site_id", how="left"
    )
)

count_cols = [f"alarm_count_{sev}" for sev in ALARM_SEVERITIES] + [
    "alarm_count_total",
    "open_ticket_count",
    "care_contact_count",
]
mart_network_health_15m = mart_network_health_15m.fillna(0, subset=count_cols).fillna(
    False, subset=["event_in_progress"]
)
mart_network_health_15m = mart_network_health_15m.withColumn(
    "gap_flag", F.col("site_kpi_gap") | F.coalesce(F.col("csr_uplink_gap"), F.lit(False))
).drop("interval_end_local", "site_kpi_gap", "csr_uplink_gap")

# COMMAND ----------

# Step 9 - Write.
write_delta_table(
    mart_network_health_15m,
    catalog,
    "nih_gold",
    "mart_network_health_15m",
    "Gold mart: site x 15-min, one wide row for the Overview page and Power "
    "BI -- site KPIs, CSR uplink, alarm/ticket/care counts, event + weather "
    "flags, gap_flag, ring/lat/lon.",
    cluster_by=["site_id", "ts_local"],
)

mart_count = spark.table(f"`{catalog}`.`nih_gold`.`mart_network_health_15m`").count()
logger.info("wrote mart_network_health_15m: %d rows", mart_count)
