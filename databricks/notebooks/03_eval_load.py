# Databricks notebook source
# MAGIC %md
# MAGIC # 03 · Eval load
# MAGIC
# MAGIC **Purpose:** Load the answer key -- `ground_truth_incidents`,
# MAGIC `replay_scenarios` (RS-01..RS-07), and `ticket_labels` -- from
# MAGIC `qih_telecom_synthetic_v1/eval/` into `nih_eval.*` Delta tables, in a
# MAGIC schema that is isolated from everything the agents and the portal can
# MAGIC read.
# MAGIC
# MAGIC **Inputs:** job/notebook widget `catalog`; eval CSVs under
# MAGIC `/Volumes/<catalog>/nih_eval/answer_key/*.csv`.
# MAGIC
# MAGIC **Outputs:** 3 Delta tables in `<catalog>.nih_eval`, plus a row-count
# MAGIC validation summary.
# MAGIC
# MAGIC **Assumptions:** `00_setup_schemas_volumes` has already run and the raw
# MAGIC files have already been uploaded to the volume.
# MAGIC
# MAGIC **How to rerun:** safe to rerun -- every table is overwritten
# MAGIC (`mode("overwrite")`), so reruns are idempotent.
# MAGIC
# MAGIC **Access control (not yet applied -- see the SQL cell at the bottom):**
# MAGIC per CLAUDE.md hard rule #2, agents, tools, prompts, and the portal must
# MAGIC never read `nih_eval` -- only the `tests/eval/` harness may. Whoever
# MAGIC provisions the agent's SQL warehouse identity (service principal or
# MAGIC user) must **not** be granted `USE SCHEMA` / `SELECT` on `nih_eval`.

# COMMAND ----------

# MAGIC %run ./_common

# COMMAND ----------

from datetime import UTC, datetime

dbutils.widgets.text("catalog", "dbx_migration_poc", "Unity Catalog catalog")
catalog = dbutils.widgets.get("catalog")

logger = configure_logging("nih.03_eval_load")

# COMMAND ----------

# Step 1 - Expected row counts, counted directly from
# qih_telecom_synthetic_v1/eval/*.csv (there is no README table for these,
# unlike bronze).
EXPECTED_EVAL_ROW_COUNTS: dict[str, int] = {
    "ground_truth_incidents": 15,
    "replay_scenarios": 7,
    "ticket_labels": 67,
}

RAW_EVAL_BASE = f"/Volumes/{catalog}/nih_eval/answer_key"

# COMMAND ----------

# Step 2 - Load each eval table: read -> add audit columns -> overwrite as
# Delta -> comment table from the data dictionary -> record its row count.
# (No apply_column_comments call: the eval tables' columns are IDs/labels
# that are self-explanatory, and data_dictionary.csv has no descriptions for
# this folder's columns.)
ingested_at_utc = datetime.now(UTC)
results: list[tuple[str, int, int, str]] = []

for table, expected_count in EXPECTED_EVAL_ROW_COUNTS.items():
    source_path = f"{RAW_EVAL_BASE}/{table}.csv"
    df = read_source_csv(source_path)
    df_audited = add_audit_columns(df, ingested_at_utc)

    target = f"`{catalog}`.`nih_eval`.`{table}`"
    df_audited.write.format("delta").mode("overwrite").option(
        "overwriteSchema", "true"
    ).saveAsTable(target)

    spark.sql(
        f"COMMENT ON TABLE {target} IS "
        f"'Eval answer key: {table}. ISOLATED -- agents, tools, prompts, and "
        f"the portal must never read this schema (CLAUDE.md hard rule #2). "
        f"Only tests/eval/ harness code may.'"
    )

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

# COMMAND ----------

validate_row_counts(results)

# COMMAND ----------

# MAGIC %md
# MAGIC ## GRANT / REVOKE statements (documented only -- NOT executed here)
# MAGIC
# MAGIC Run these manually, once the agent's SQL warehouse identity (service
# MAGIC principal or user) is known, replacing `<agent_principal>`. This
# MAGIC notebook deliberately does not execute them: the identity doesn't
# MAGIC exist yet at M2-A, and granting access is a one-time admin action, not
# MAGIC part of an idempotent data-load job.
# MAGIC
# MAGIC ```sql
# MAGIC -- Make sure the agent identity can never see the answer key.
# MAGIC REVOKE ALL PRIVILEGES ON SCHEMA dbx_migration_poc.nih_eval FROM `<agent_principal>`;
# MAGIC
# MAGIC -- What it SHOULD be granted instead, on the schemas it is allowed to read:
# MAGIC GRANT USE SCHEMA, SELECT ON SCHEMA dbx_migration_poc.nih_bronze TO `<agent_principal>`;
# MAGIC GRANT USE SCHEMA, SELECT ON SCHEMA dbx_migration_poc.nih_reference TO `<agent_principal>`;
# MAGIC GRANT USE SCHEMA, SELECT ON SCHEMA dbx_migration_poc.nih_silver TO `<agent_principal>`;
# MAGIC GRANT USE SCHEMA, SELECT ON SCHEMA dbx_migration_poc.nih_gold TO `<agent_principal>`;
# MAGIC ```
