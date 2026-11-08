# Databricks notebook source
# MAGIC %md
# MAGIC # _common · shared helpers for the nih_data_foundation job
# MAGIC
# MAGIC **Purpose:** Not a job task itself. Pulled into `01_bronze_load`,
# MAGIC `02_reference_load`, and `03_eval_load` via `%run ./_common`, since all
# MAGIC three repeat the same load pattern: read a source CSV leniently, add
# MAGIC audit columns, comment columns from the data dictionary, and validate
# MAGIC row counts against an expected-count table.
# MAGIC
# MAGIC **Inputs:** none of its own -- functions take `catalog` / paths as
# MAGIC arguments from the calling notebook.
# MAGIC
# MAGIC **Outputs:** none -- a library of pure helper functions plus two
# MAGIC functions (`apply_column_comments`, `write_delta_table`) that run DDL.
# MAGIC
# MAGIC **How to rerun:** not run directly; re-running the calling notebook
# MAGIC re-runs this cell first.
# MAGIC
# MAGIC **M2-B note:** silver/gold notebooks additionally `%run ./_transforms`
# MAGIC for the pure cast/time/gap/geo/aggregation helpers -- this file stays
# MAGIC scoped to logging, audit columns, and table-write/comment plumbing.

# COMMAND ----------

import logging
from datetime import datetime

from pyspark.sql import DataFrame
from pyspark.sql import functions as F


def configure_logging(name: str) -> logging.Logger:
    """Configure the root logger (once) and return a named logger.

    Args:
        name: Logger name, typically the calling notebook's own name
            (e.g. "nih.01_bronze_load").

    Returns:
        A configured logger.
    """
    logging.basicConfig(
        level="INFO", format="%(asctime)s %(levelname)-8s %(name)s: %(message)s"
    )
    return logging.getLogger(name)


def read_source_csv(path: str) -> DataFrame:
    """Read a bronze/reference/eval source CSV with the shared, lenient options.

    Ticket descriptions and work notes contain embedded newlines and commas,
    so every source file is read with `multiLine` plus a quote escape, and
    with no schema inference -- every column comes back as a string (bronze
    stays faithful to the source; casting happens in silver, M2-B).

    Args:
        path: Unity Catalog volume path to the CSV file.

    Returns:
        A DataFrame with every column as StringType.

    Raises:
        RuntimeError: If the file can't be read, with the exact path and a
            directory listing attached -- read failures otherwise surface a
            generic Spark trace with no indication of which of the many
            tables this job loads was the one that failed, or whether the
            file was even visible to the cluster at the time.

    Note:
        Never stage a source file under a name starting with `_` or `.` --
        Spark's Hadoop-based file readers silently treat those as
        hidden/temp output markers (like `_SUCCESS`) and exclude them from
        reads, even when given the exact file path, which otherwise fails
        here with a confusing "unable to infer schema" error. This is why
        `knowledge_vault/_doc_index.csv` is staged as `doc_index.csv` (see
        scripts/upload_raw.md).
    """
    try:
        df = (
            spark.read.option("header", "true")
            .option("multiLine", "true")
            .option("escape", '"')
            .csv(path)
        )
        # Force column resolution now (instead of leaving it lazy) so a
        # missing/unreadable file fails here, with the path in context,
        # rather than later inside some unrelated-looking line of the caller.
        _ = df.columns
        return df
    except Exception as exc:
        parent_dir = path.rsplit("/", 1)[0]
        try:
            listing = [entry.path for entry in dbutils.fs.ls(parent_dir)]
        except Exception as ls_exc:  # noqa: BLE001 - diagnostic only
            listing = f"<could not list {parent_dir!r}: {ls_exc}>"
        raise RuntimeError(
            f"failed to read source CSV at {path!r}; directory listing of "
            f"{parent_dir!r}: {listing}"
        ) from exc


BRONZE_AUDIT_COLUMNS = ["_source_file", "_ingested_at_utc", "_row_hash"]


def drop_audit_columns(df: DataFrame) -> DataFrame:
    """Drop the bronze audit columns (`_source_file`, `_ingested_at_utc`, `_row_hash`).

    Silver/gold are rebuilt-from-scratch demo tables, not an append-only
    pipeline that needs bronze-row provenance -- carrying these columns
    forward serves no purpose, and silently breaks the first gold join of
    two silver tables on a partial key (e.g. fact_changes joining
    chg_change_targets to chg_changes on change_id alone): each side still
    carries its own copy of all three columns, and `saveAsTable` then sees
    duplicate column names (`COLUMN_ALREADY_EXISTS`). Called immediately
    after every `spark.table(...nih_bronze...)` read in 10-13_silver_*.py.

    Args:
        df: DataFrame freshly read from a `nih_bronze` table.

    Returns:
        `df` with the three audit columns removed.
    """
    return df.drop(*BRONZE_AUDIT_COLUMNS)


def add_audit_columns(df: DataFrame, ingested_at_utc: datetime) -> DataFrame:
    """Add `_source_file`, `_ingested_at_utc`, and `_row_hash` audit columns.

    Args:
        df: Source DataFrame (string columns only).
        ingested_at_utc: A single UTC timestamp computed once per notebook
            run, so every row loaded in that run carries the same value.

    Returns:
        The DataFrame with the three audit columns appended.
    """
    row_hash = F.sha2(
        F.concat_ws("||", *[F.coalesce(F.col(c), F.lit("")) for c in df.columns]),
        256,
    )
    return (
        # input_file_name() is blocked under Unity Catalog's standard access
        # mode (USER_ISOLATION); the hidden _metadata.file_path column is the
        # UC-supported equivalent.
        df.withColumn("_source_file", F.col("_metadata.file_path"))
        .withColumn("_ingested_at_utc", F.lit(ingested_at_utc))
        .withColumn("_row_hash", row_hash)
    )


def load_data_dictionary(catalog: str) -> DataFrame:
    """Load data_dictionary.csv from the staged raw-files volume.

    The dictionary CSV is staged alongside the bronze CSVs (see
    `scripts/upload_raw.md`), not loaded as a table yet when bronze runs.

    Args:
        catalog: Unity Catalog catalog name.

    Returns:
        A DataFrame with columns folder, table, column, dtype, description.
    """
    path = f"/Volumes/{catalog}/nih_bronze/raw_files/reference/data_dictionary.csv"
    return read_source_csv(path)


def apply_column_comments(
    catalog: str,
    schema: str,
    table: str,
    folder: str,
    dictionary_df: DataFrame,
) -> None:
    """Apply column comments from the data dictionary to a managed table.

    Only columns with a non-empty `description` in the dictionary get a
    comment; most dictionary rows have none, which is expected.

    Args:
        catalog: Unity Catalog catalog name.
        schema: Target schema, e.g. "nih_bronze".
        table: Target table name.
        folder: Dictionary `folder` value to filter on -- "bronze",
            "reference", or "eval".
        dictionary_df: The DataFrame returned by `load_data_dictionary`.
    """
    rows = (
        dictionary_df.filter((F.col("folder") == folder) & (F.col("table") == table))
        .select("column", "description")
        .collect()
    )
    for row in rows:
        description = (row["description"] or "").strip()
        if not description:
            continue
        escaped = description.replace("'", "''")
        spark.sql(
            f"ALTER TABLE `{catalog}`.`{schema}`.`{table}` "
            f"ALTER COLUMN `{row['column']}` COMMENT '{escaped}'"
        )


def write_delta_table(
    df: DataFrame,
    catalog: str,
    schema: str,
    table: str,
    comment: str,
    cluster_by: list[str] | None = None,
) -> str:
    """Overwrite a managed Delta table and set its comment (silver/gold writer).

    The silver/gold counterpart of the bronze/reference/eval write pattern in
    01-03: full overwrite (these are small, rebuilt-from-scratch demo tables,
    not incrementally merged), plus an optional `CLUSTER BY` for the larger
    gold fact tables that agents/Power BI will filter by key + time.

    Args:
        df: DataFrame to write.
        catalog: Unity Catalog catalog name.
        schema: Target schema, "nih_silver" or "nih_gold".
        table: Target table name.
        comment: Table-level `COMMENT ON TABLE` text.
        cluster_by: Optional column names for Delta liquid clustering (e.g.
            `["site_id", "ts_local"]`); omitted for small dimension-shaped
            tables where clustering has no benefit.

    Returns:
        The fully-qualified target table name, for logging/validation.
    """
    target = f"`{catalog}`.`{schema}`.`{table}`"
    writer = df.write.format("delta").mode("overwrite").option("overwriteSchema", "true")
    if cluster_by:
        writer = writer.clusterBy(*cluster_by)
    writer.saveAsTable(target)

    escaped_comment = comment.replace("'", "''")
    spark.sql(f"COMMENT ON TABLE {target} IS '{escaped_comment}'")
    return target


def validate_row_counts(results: list[tuple[str, int, int, str]]) -> None:
    """Print a table/expected/actual/status summary and raise on any mismatch.

    Args:
        results: One (table, expected, actual, status) tuple per loaded table.

    Raises:
        AssertionError: If any table's actual row count did not match its
            expected count.
    """
    header = f"{'table':<28}{'expected':>10}{'actual':>10}  status"
    print(header)
    print("-" * len(header))
    mismatches = []
    for table, expected, actual, status in results:
        print(f"{table:<28}{expected:>10}{actual:>10}  {status}")
        if status != "OK":
            mismatches.append(table)
    if mismatches:
        raise AssertionError(
            "Row-count mismatch for: "
            + ", ".join(mismatches)
            + ". A mismatch on tt_tickets usually means a multiLine/escape problem."
        )
