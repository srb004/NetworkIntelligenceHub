# Databricks notebook source
# MAGIC %md
# MAGIC # 00 · Setup schemas and volumes
# MAGIC
# MAGIC **Purpose:** Idempotently create the five `nih_*` schemas and the
# MAGIC three managed volumes used to stage raw files, inside the shared
# MAGIC `dbx_migration_poc` catalog.
# MAGIC
# MAGIC **Inputs:** job/notebook widget `catalog` (Unity Catalog catalog name).
# MAGIC
# MAGIC **Outputs:** schemas `nih_bronze`, `nih_reference`, `nih_silver`,
# MAGIC `nih_gold`, `nih_eval`; volumes `nih_bronze.raw_files`,
# MAGIC `nih_reference.kb_docs`, `nih_eval.answer_key`.
# MAGIC
# MAGIC **Assumptions:** the catalog already exists and is shared with other
# MAGIC projects -- this notebook creates and touches ONLY `nih_*` schemas
# MAGIC inside it, never any other schema.
# MAGIC
# MAGIC **How to rerun:** safe to rerun at any time; every statement is
# MAGIC `CREATE ... IF NOT EXISTS`.

# COMMAND ----------

# MAGIC %run ./_common

# COMMAND ----------

dbutils.widgets.text("catalog", "dbx_migration_poc", "Unity Catalog catalog")
catalog = dbutils.widgets.get("catalog")

logger = configure_logging("nih.00_setup_schemas_volumes")

# COMMAND ----------

# Step 1 - Schemas owned by this project. Source: docs/05_data_plan.md
# "Schemas" table (nih_bronze, nih_reference, nih_silver, nih_gold, nih_eval).
NIH_SCHEMAS = ["nih_bronze", "nih_reference", "nih_silver", "nih_gold", "nih_eval"]

for schema in NIH_SCHEMAS:
    spark.sql(f"CREATE SCHEMA IF NOT EXISTS `{catalog}`.`{schema}`")
    logger.info("ensured schema %s.%s", catalog, schema)

# COMMAND ----------

# Step 2 - Managed volumes used to stage raw files before loading them into
# tables. Source: prompts/M2A_databricks_bronze.md Step 2.
NIH_VOLUMES = [
    ("nih_bronze", "raw_files"),
    ("nih_reference", "kb_docs"),
    ("nih_eval", "answer_key"),
]

for schema, volume in NIH_VOLUMES:
    spark.sql(f"CREATE VOLUME IF NOT EXISTS `{catalog}`.`{schema}`.`{volume}`")
    logger.info("ensured volume %s.%s.%s", catalog, schema, volume)

# COMMAND ----------

# MAGIC %md
# MAGIC ## Verification
# MAGIC Visual check of what this run ensured, shown in the job's output.

# COMMAND ----------

display(spark.sql(f"SHOW SCHEMAS IN `{catalog}` LIKE 'nih_*'"))

# COMMAND ----------

for schema, volume in NIH_VOLUMES:
    display(spark.sql(f"DESCRIBE VOLUME `{catalog}`.`{schema}`.`{volume}`"))
