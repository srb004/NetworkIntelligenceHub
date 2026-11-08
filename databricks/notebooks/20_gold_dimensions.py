# Databricks notebook source
# MAGIC %md
# MAGIC # 20 · Gold dimensions
# MAGIC
# MAGIC **Purpose:** Build the gold dimension tables (`dim_site`, `dim_cell`,
# MAGIC `topology_edges`) and the one Unity Catalog SQL table function
# MAGIC (`fn_csr_sw_asof`) that every later RCA agent tool (M3) will use for
# MAGIC point-in-time CSR software lookups.
# MAGIC
# MAGIC **Inputs:** job/notebook widget `catalog`;
# MAGIC `nih_silver.{inventory_sites, inventory_cells, inventory_transport_nodes,
# MAGIC inventory_transport_links, inventory_sw_history}`.
# MAGIC
# MAGIC **Outputs:** `nih_gold.{dim_site, dim_cell, topology_edges}`;
# MAGIC `nih_gold.fn_csr_sw_asof(as_of TIMESTAMP)`.
# MAGIC
# MAGIC **Assumptions:** `10_silver_inventory` has already run this job.
# MAGIC
# MAGIC **How to rerun:** safe to rerun -- tables are overwritten, the function
# MAGIC is `CREATE OR REPLACE`d.
# MAGIC
# MAGIC **Leakage guard (CLAUDE.md section 5):** `fn_csr_sw_asof` reads only
# MAGIC `nih_silver.inventory_sw_history`, never
# MAGIC `inventory_transport_nodes.sw_build_end_of_period` (the renamed,
# MAGIC leak-risk "current" column from 10_silver_inventory) -- that column is
# MAGIC never selected into any gold object in this notebook or any other.
# MAGIC
# MAGIC **Topology note:** `inventory_transport_nodes` has 55 rows -- 50 `CSR`
# MAGIC (one per site) and 5 `AGG` (one per ring, `site_id` NULL). The ring
# MAGIC aggregation uplinks' far end (`CORE-PE-0x`) is not itself a node row
# MAGIC (an off-network core PE) -- `topology_edges` infers `z_node_type='CORE'`
# MAGIC whenever a link's far-end node isn't found in `inventory_transport_nodes`.

# COMMAND ----------

# MAGIC %run ./_common

# COMMAND ----------

# MAGIC %run ./_transforms

# COMMAND ----------

dbutils.widgets.text("catalog", "dbx_migration_poc", "Unity Catalog catalog")
catalog = dbutils.widgets.get("catalog")

logger = configure_logging("nih.20_gold_dimensions")

# COMMAND ----------

# Step 1 - dim_site: all of inventory_sites, unchanged (no sw-build leakage
# risk here -- this table never had the end-of-period column).
sites_silver = spark.table(f"`{catalog}`.`nih_silver`.`inventory_sites`")
dim_site = sites_silver

# COMMAND ----------

# Step 2 - dim_cell: inventory_cells + ring_id/site_name joined from
# dim_site, so agents/BI never need a second join just to get a cell's ring.
cells_silver = spark.table(f"`{catalog}`.`nih_silver`.`inventory_cells`")
dim_cell = cells_silver.join(
    dim_site.select("site_id", "site_name", "ring_id"), on="site_id", how="left"
)

# COMMAND ----------

# Step 3 - topology_edges: links + node-type/ring/site lookups on both ends.
# a_node is always a CSR or AGG (both present in inventory_transport_nodes);
# z_node is a CSR/AGG for ring-member links, or an off-network CORE-PE-0x
# node for agg_uplink links (not itself a row in inventory_transport_nodes).
nodes_silver = spark.table(f"`{catalog}`.`nih_silver`.`inventory_transport_nodes`")

a_lookup = nodes_silver.select(
    F.col("node_id").alias("a_node"),
    F.col("node_type").alias("a_node_type"),
    F.col("site_id").alias("a_site_id"),
    F.col("ring_id").alias("ring_id"),
)
z_lookup = nodes_silver.select(
    F.col("node_id").alias("z_node"),
    F.col("node_type").alias("z_node_type"),
    F.col("site_id").alias("z_site_id"),
)

links_silver = spark.table(f"`{catalog}`.`nih_silver`.`inventory_transport_links`")
topology_edges = (
    links_silver.join(a_lookup, on="a_node", how="left")
    .join(z_lookup, on="z_node", how="left")
    .withColumn("z_node_type", F.coalesce(F.col("z_node_type"), F.lit("CORE")))
    .select(
        "link_id",
        "link_type",
        "a_node",
        "a_node_type",
        "a_site_id",
        "z_node",
        "z_node_type",
        "z_site_id",
        "ring_id",
        "medium",
        "port_speed_mbps",
        "shaped_rate_mbps",
        "circuit_id",
        "circuit_provider",
        "topology_note",
    )
)

# COMMAND ----------

# Step 4 - Write the three dimension tables.
write_delta_table(
    dim_site,
    catalog,
    "nih_gold",
    "dim_site",
    "Gold dimension: 50 sites, one row per site_id.",
    cluster_by=["site_id"],
)
write_delta_table(
    dim_cell,
    catalog,
    "nih_gold",
    "dim_cell",
    "Gold dimension: 150 cells, one row per cell_id, with ring_id/site_name "
    "joined from dim_site.",
    cluster_by=["cell_id"],
)
write_delta_table(
    topology_edges,
    catalog,
    "nih_gold",
    "topology_edges",
    "Gold dimension: 55 transport links (CSR<->AGG<->CORE), with node types, "
    "site/ring on both ends, medium, and circuit provider.",
    cluster_by=["link_id"],
)

for table, expected_count in (
    ("dim_site", 50),
    ("dim_cell", 150),
    ("topology_edges", 55),
):
    actual_count = spark.table(f"`{catalog}`.`nih_gold`.`{table}`").count()
    logger.info(
        "wrote %s: expected=%d actual=%d",
        table,
        expected_count,
        actual_count,
    )
    assert actual_count == expected_count, f"{table}: expected {expected_count}, got {actual_count}"

# COMMAND ----------

# MAGIC %md
# MAGIC ## Step 5 - `fn_csr_sw_asof`: point-in-time CSR software build
# MAGIC
# MAGIC Unity Catalog SQL table function. Reads only `inventory_sw_history`
# MAGIC joined to `inventory_transport_nodes` filtered to `node_type = 'CSR'` --
# MAGIC never the leak-risk `sw_build_end_of_period` column. `effective_to_local
# MAGIC IS NULL` means the build is still active as of `as_of`.

# COMMAND ----------

spark.sql(
    f"""
    CREATE OR REPLACE FUNCTION `{catalog}`.`nih_gold`.`fn_csr_sw_asof`(as_of TIMESTAMP)
    RETURNS TABLE (
        node_id STRING,
        site_id STRING,
        ring_id STRING,
        sw_build STRING,
        effective_from TIMESTAMP,
        change_id STRING
    )
    COMMENT 'Gold function: CSR router software build valid at as_of. '
            'Point-in-time lookup over inventory_sw_history -- never the '
            'end-of-period inventory_transport_nodes column (replay-safe).'
    RETURN
        SELECT n.node_id, n.site_id, n.ring_id, h.sw_build,
               h.effective_from_local AS effective_from, h.change_id
        FROM `{catalog}`.`nih_silver`.`inventory_sw_history` h
        JOIN `{catalog}`.`nih_silver`.`inventory_transport_nodes` n
          ON h.node_id = n.node_id
        WHERE n.node_type = 'CSR'
          AND h.effective_from_local <= as_of
          AND (h.effective_to_local IS NULL OR h.effective_to_local > as_of)
    """
)
logger.info("created/replaced function %s.nih_gold.fn_csr_sw_asof", catalog)

# COMMAND ----------

# MAGIC %md
# MAGIC ## Verification
# MAGIC Spot-check: as of 2026-10-30 19:15 local, the function should return
# MAGIC the 12 Riverside East CHG-1027-014 CSRs plus the 2 earlier Northgate
# MAGIC pilot CSRs on build 7.5.0 -- confirmed properly in 30_data_quality_eda.

# COMMAND ----------

display(
    spark.sql(
        f"SELECT * FROM `{catalog}`.`nih_gold`.`fn_csr_sw_asof`(TIMESTAMP'2026-10-30 19:15:00') "
        f"WHERE sw_build = '7.5.0' ORDER BY node_id"
    )
)
