# Databricks notebook source
# MAGIC %md
# MAGIC # 02 · Reference load
# MAGIC
# MAGIC **Purpose:** Load the taxonomy, action catalog, KPI definitions, query
# MAGIC library, and data dictionary CSVs from
# MAGIC `qih_telecom_synthetic_v1/reference/`, plus the knowledge-vault document
# MAGIC index (`knowledge_vault/_doc_index.csv`), into `nih_reference.*` Delta
# MAGIC tables. These feed the RAG assistant and the agents' Vega
# MAGIC (text-to-SQL) tool in later milestones.
# MAGIC
# MAGIC **Inputs:** job/notebook widget `catalog`; reference CSVs under
# MAGIC `/Volumes/<catalog>/nih_bronze/raw_files/reference/*.csv`; the doc index
# MAGIC under `/Volumes/<catalog>/nih_reference/kb_docs/_doc_index.csv`.
# MAGIC
# MAGIC **Outputs:** 6 Delta tables in `<catalog>.nih_reference`: `taxonomy`,
# MAGIC `action_catalog`, `kpi_definitions`, `query_library`,
# MAGIC `data_dictionary`, `kv_doc_index`; plus a row-count validation summary.
# MAGIC
# MAGIC **Assumptions:** `00_setup_schemas_volumes` has already run and the raw
# MAGIC files have already been uploaded to the volumes.
# MAGIC
# MAGIC **How to rerun:** safe to rerun -- every table is overwritten
# MAGIC (`mode("overwrite")`), so reruns are idempotent.

# COMMAND ----------

# MAGIC %run ./_common

# COMMAND ----------

from datetime import UTC, datetime

dbutils.widgets.text("catalog", "dbx_migration_poc", "Unity Catalog catalog")
catalog = dbutils.widgets.get("catalog")

logger = configure_logging("nih.02_reference_load")

# COMMAND ----------

# Step 1 - Expected row counts, counted directly from
# qih_telecom_synthetic_v1/reference/*.csv and knowledge_vault/_doc_index.csv
# (there is no README table for these, unlike bronze).
EXPECTED_REFERENCE_ROW_COUNTS: dict[str, int] = {
    "taxonomy": 22,
    "action_catalog": 11,
    "kpi_definitions": 12,
    "query_library": 20,
    "data_dictionary": 238,
    "kv_doc_index": 12,
}

# Each table's source path differs: the first five were staged alongside
# bronze (scripts/upload_raw.md maps reference/* -> nih_bronze/raw_files/),
# while the doc index was staged into nih_reference/kb_docs/ with the rest of
# the knowledge vault -- under "doc_index.csv", NOT the source's leading-
# underscore name "_doc_index.csv". Spark's Hadoop-based file readers treat
# `_`/`.`-prefixed files as hidden/temp markers and silently skip them even
# when given the exact path (see the Note on read_source_csv in _common.py).
REFERENCE_TABLE_SOURCE_PATHS: dict[str, str] = {
    "taxonomy": f"/Volumes/{catalog}/nih_bronze/raw_files/reference/taxonomy.csv",
    "action_catalog": f"/Volumes/{catalog}/nih_bronze/raw_files/reference/action_catalog.csv",
    "kpi_definitions": f"/Volumes/{catalog}/nih_bronze/raw_files/reference/kpi_definitions.csv",
    "query_library": f"/Volumes/{catalog}/nih_bronze/raw_files/reference/query_library.csv",
    "data_dictionary": f"/Volumes/{catalog}/nih_bronze/raw_files/reference/data_dictionary.csv",
    "kv_doc_index": f"/Volumes/{catalog}/nih_reference/kb_docs/doc_index.csv",
}

# COMMAND ----------

# Step 2 - Load the data dictionary once; reused to comment every table below
# (folder == "reference"). kv_doc_index has no dictionary entries -- it is a
# new table introduced by this project, so it simply gets no column comments.
dictionary_df = load_data_dictionary(catalog).cache()

# COMMAND ----------

# Step 3 - Load each reference table the same way bronze does: read -> add
# audit columns -> overwrite as Delta -> comment from the data dictionary ->
# record its row count for the validation summary.
ingested_at_utc = datetime.now(UTC)
results: list[tuple[str, int, int, str]] = []

for table, expected_count in EXPECTED_REFERENCE_ROW_COUNTS.items():
    source_path = REFERENCE_TABLE_SOURCE_PATHS[table]
    df = read_source_csv(source_path)
    df_audited = add_audit_columns(df, ingested_at_utc)

    target = f"`{catalog}`.`nih_reference`.`{table}`"
    df_audited.write.format("delta").mode("overwrite").option(
        "overwriteSchema", "true"
    ).saveAsTable(target)

    spark.sql(
        f"COMMENT ON TABLE {target} IS "
        f"'Reference: {table} for the RCA agents and the Ask-the-Network "
        f"(Vega) tool. See nih_reference.data_dictionary for column details.'"
    )
    apply_column_comments(catalog, "nih_reference", table, "reference", dictionary_df)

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
