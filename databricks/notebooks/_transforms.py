# Databricks notebook source
# MAGIC %md
# MAGIC # _transforms · pure helpers for the silver/gold layer (M2-B)
# MAGIC
# MAGIC **Purpose:** Not a job task itself. Pulled into `10_silver_inventory`
# MAGIC through `22_gold_mart` via `%run ./_transforms`. Unlike `_common.py`
# MAGIC (logging/audit/row-count helpers for the bronze "load as-is" pattern),
# MAGIC every function here is a pure PySpark transform used to build silver
# MAGIC and gold: type casting, UTC/local time pairs, expected-interval grids
# MAGIC and gap detection, haversine distance, and counter-first aggregation.
# MAGIC Pure functions (DataFrame/Column arguments, no `dbutils` or notebook
# MAGIC globals) so each one is easy to read and verify in isolation, per the
# MAGIC coding-standards skill.
# MAGIC
# MAGIC **Inputs:** none of its own -- functions take DataFrames/Columns from
# MAGIC the calling notebook.
# MAGIC
# MAGIC **Outputs:** none -- a library of pure helper functions.
# MAGIC
# MAGIC **How to rerun:** not run directly; re-running a calling notebook
# MAGIC re-runs this cell first.

# COMMAND ----------

from __future__ import annotations

from pyspark.sql import Column, DataFrame, SparkSession
from pyspark.sql import functions as F

# Step 0 - Named constants.
#
# fm_alarms timestamps are UTC; every other table is local market time
# (EDT, UTC-4). The dataset window (3-31 Oct 2026) is entirely before DST
# ends (1 Nov 2026), so one fixed offset is correct for the whole window --
# see docs/05_data_plan.md "Silver rules" and CLAUDE.md section 5.
MARKET_UTC_OFFSET_HOURS = -4

# Mean earth radius (IUGG), used by haversine_km. A full geo library would
# be overkill for the one distance check this project needs (venue -> site).
EARTH_RADIUS_KM = 6371.0088


def cast_columns(df: DataFrame, column_types: dict[str, str]) -> DataFrame:
    """Cast named columns to their target Spark SQL type.

    Values that don't parse as the target type become NULL (Spark's default
    `cast` behaviour) rather than raising -- the calling notebook counts
    these with `count_unparseable_values` and logs them, per the "no silent
    data loss" rule in docs/05_data_plan.md / the M2-B spec.

    Args:
        df: Source DataFrame (string columns, as bronze loads them).
        column_types: Mapping of column name -> Spark SQL type name, e.g.
            {"latitude": "double", "commissioned_year": "int"}. Only the
            listed columns are touched; every other column passes through
            unchanged.

    Returns:
        DataFrame with the listed columns cast.
    """
    for column, spark_type in column_types.items():
        df = df.withColumn(column, F.col(column).cast(spark_type))
    return df


def count_unparseable_values(
    raw_df: DataFrame, cast_df: DataFrame, columns: list[str]
) -> dict[str, int]:
    """Count values that `cast()` turned into NULL, per column.

    Compares "empty-or-null before" vs "null after" in one aggregate pass
    each, rather than row-by-row -- cheap even on the 400k+-row PM tables.

    Args:
        raw_df: Pre-cast DataFrame (string columns).
        cast_df: Post-cast DataFrame, same rows as raw_df.
        columns: Columns to check.

    Returns:
        Mapping of column -> count of values that failed to parse. Only
        columns with at least one failure are included.
    """

    def _null_or_empty(col: str) -> Column:
        return F.col(col).isNull() | (F.trim(F.col(col).cast("string")) == "")

    before = (
        raw_df.select(
            *[F.sum(F.when(_null_or_empty(c), 1).otherwise(0)).alias(c) for c in columns]
        )
        .first()
        .asDict()
    )
    after = (
        cast_df.select(
            *[F.sum(F.when(F.col(c).isNull(), 1).otherwise(0)).alias(c) for c in columns]
        )
        .first()
        .asDict()
    )
    return {c: after[c] - before[c] for c in columns if (after[c] - before[c]) > 0}


def add_dual_tz_columns(df: DataFrame, col: str, source_is_utc: bool) -> DataFrame:
    """Add `{col}_utc` and `{col}_local` alongside an existing timestamp column.

    Args:
        df: DataFrame containing `col`, already cast to a timestamp type.
        col: Base name of the timestamp column, e.g. "event_time".
        source_is_utc: True if `col` is already UTC (fm_alarms); False if
            `col` is local market time (every other table).

    Returns:
        `df` with `{col}_utc` and `{col}_local` columns added. The original
        `col` is left in place -- callers drop it once the pair exists, so
        no ambiguous (timezone-less-looking) column name survives into
        silver/gold.
    """
    offset = F.expr(f"INTERVAL '{MARKET_UTC_OFFSET_HOURS}' HOURS")
    if source_is_utc:
        utc_col, local_col = F.col(col), F.col(col) + offset
    else:
        local_col, utc_col = F.col(col), F.col(col) - offset
    return df.withColumn(f"{col}_utc", utc_col).withColumn(f"{col}_local", local_col)


def expected_time_grid(
    spark: SparkSession,
    entity_ids: DataFrame,
    entity_col: str,
    start_ts: str,
    end_ts: str,
    interval_minutes: int,
) -> DataFrame:
    """Build the expected entity x time-interval grid, for gap detection.

    Args:
        spark: Active SparkSession, passed explicitly rather than read from
            a notebook global, so this function stays testable in isolation.
        entity_ids: DataFrame with one row per entity, containing `entity_col`.
        entity_col: Entity id column name, e.g. "cell_id" or "link_id".
        start_ts: Inclusive grid start, "yyyy-MM-dd HH:mm:ss" local time.
        end_ts: Inclusive grid end (the last interval start <= end_ts).
        interval_minutes: Grid step -- 15 for cells, 5 for transport links.

    Returns:
        DataFrame with one row per (entity_col, ts_local) expected interval.
    """
    step_seconds = interval_minutes * 60
    intervals = spark.sql(
        f"""
        SELECT explode(sequence(
            to_timestamp('{start_ts}'),
            to_timestamp('{end_ts}'),
            INTERVAL {step_seconds} SECONDS
        )) AS ts_local
        """
    )
    return entity_ids.select(entity_col).distinct().crossJoin(intervals)


def detect_gaps(
    grid_df: DataFrame,
    actual_df: DataFrame,
    entity_col: str,
    ts_col: str,
    entity_type: str,
    known_gap_windows: list[tuple[str, str, str]],
) -> DataFrame:
    """Anti-join the expected grid against actuals to find missing intervals.

    Args:
        grid_df: Output of `expected_time_grid` -- (entity_col, ts_local).
        actual_df: Actual silver PM data, containing `entity_col`/`ts_col`.
        entity_col: Shared entity id column name.
        ts_col: Local timestamp column name in `actual_df` (grid_df's own
            timestamp column is always named "ts_local").
        entity_type: Literal written to the output "entity_type" column --
            "cell" or "link".
        known_gap_windows: (label, start_ts, end_ts) local-time windows that
            explain a gap -- the Vendor B EMS outage (20 Oct) and the
            transport collector outage (25 Oct). Anything outside these
            windows is labelled "random", matching the ~0.3% background gap
            rate documented in docs/05_data_plan.md.

    Returns:
        DataFrame (entity_type, entity_id, ts_local, gap_reason_guess) --
        the exact shape of `nih_silver.pm_gaps`.
    """
    missing = grid_df.join(
        actual_df.select(
            F.col(entity_col).alias("_actual_entity"), F.col(ts_col).alias("_actual_ts")
        ),
        on=(grid_df[entity_col] == F.col("_actual_entity"))
        & (grid_df["ts_local"] == F.col("_actual_ts")),
        how="left_anti",
    )

    reason = F.lit("random")
    for label, start_ts, end_ts in known_gap_windows:
        reason = F.when(
            F.col("ts_local").between(F.lit(start_ts), F.lit(end_ts)), F.lit(label)
        ).otherwise(reason)

    return missing.select(
        F.lit(entity_type).alias("entity_type"),
        F.col(entity_col).alias("entity_id"),
        F.col("ts_local"),
        reason.alias("gap_reason_guess"),
    )


def haversine_km(lat1: Column, lon1: Column, lat2: Column, lon2: Column) -> Column:
    """Great-circle distance in km between two lat/lon points.

    Used to find venue-proximate sites for `fact_events_context`: compares a
    venue's lat/lon against every site's lat/lon. No external geo library --
    this is the only distance calculation this project needs.

    Args:
        lat1: Latitude of point 1, degrees.
        lon1: Longitude of point 1, degrees.
        lat2: Latitude of point 2, degrees.
        lon2: Longitude of point 2, degrees.

    Returns:
        Column of distances in kilometers.
    """
    lat1_rad, lon1_rad = F.radians(lat1), F.radians(lon1)
    lat2_rad, lon2_rad = F.radians(lat2), F.radians(lon2)
    dlat = lat2_rad - lat1_rad
    dlon = lon2_rad - lon1_rad
    a = F.sin(dlat / 2) ** 2 + F.cos(lat1_rad) * F.cos(lat2_rad) * F.sin(dlon / 2) ** 2
    central_angle = 2 * F.asin(F.sqrt(a))
    return F.lit(EARTH_RADIUS_KM) * central_angle


def sum_counters_then_ratio(
    df: DataFrame,
    group_cols: list[str],
    numerator_col: str,
    denominator_col: str,
    ratio_col: str,
    pct: bool = True,
) -> DataFrame:
    """Sum counters across a group, then divide -- never average a ratio.

    Telecom KPIs like RRC setup success rate must be computed from summed
    counters (successes / attempts), not by averaging per-row percentages,
    which silently over-weights low-traffic cells/intervals. See the
    telecom-network-analytics skill and CLAUDE.md section 5.

    Args:
        df: DataFrame with `numerator_col` and `denominator_col` counters.
        group_cols: Columns to group by, e.g. ["site_id", "ts_local"].
        numerator_col: Counter column summed as the ratio's numerator.
        denominator_col: Counter column summed as the ratio's denominator.
        ratio_col: Name of the output ratio column.
        pct: If True (default), multiply the ratio by 100.

    Returns:
        DataFrame grouped by `group_cols`, with the summed counters and the
        computed `ratio_col` (NULL when the summed denominator is 0, e.g. a
        cell with no traffic that interval -- never a divide-by-zero).
    """
    multiplier = 100.0 if pct else 1.0
    summed = df.groupBy(*group_cols).agg(
        F.sum(numerator_col).alias(numerator_col),
        F.sum(denominator_col).alias(denominator_col),
    )
    return summed.withColumn(
        ratio_col,
        F.when(
            F.col(denominator_col) > 0,
            F.col(numerator_col) / F.col(denominator_col) * multiplier,
        ),
    )


def weighted_average(
    df: DataFrame,
    group_cols: list[str],
    value_col: str,
    weight_col: str,
    result_col: str,
) -> DataFrame:
    """Weighted mean of `value_col` by `weight_col`, grouped by `group_cols`.

    Args:
        df: Source DataFrame.
        group_cols: Columns to group by.
        value_col: Column to average.
        weight_col: Column (or pre-computed expression column) to weight
            by -- e.g. dl_volume_gb for throughput, avg_active_users for
            latency, util_out_pct*shaped_rate_mbps for ring loss. Compute
            the weight expression before calling this function if it isn't
            already a plain column.
        result_col: Name of the output weighted-average column.

    Returns:
        DataFrame grouped by `group_cols` with the weighted average (NULL
        when the summed weight is 0).
    """
    weighted_sum = F.sum(F.col(value_col) * F.col(weight_col))
    weight_total = F.sum(weight_col)
    return df.groupBy(*group_cols).agg(
        F.when(weight_total > 0, weighted_sum / weight_total).alias(result_col)
    )


def floor_to_interval(ts_col: Column, minutes: int) -> Column:
    """Floor a timestamp down to the start of its N-minute interval.

    Used to bucket 5-min transport intervals into 15-min windows for
    `fact_ring_transport_15m` and the CSR-uplink columns in
    `mart_network_health_15m`.

    Args:
        ts_col: Timestamp column to bucket.
        minutes: Bucket width in minutes (must divide 60 evenly).

    Returns:
        Column with each timestamp floored to its `minutes`-wide bucket.
    """
    step_seconds = minutes * 60
    epoch = F.unix_timestamp(ts_col)
    floored_epoch = (F.floor(epoch / F.lit(step_seconds)) * F.lit(step_seconds)).cast("long")
    return F.to_timestamp(F.from_unixtime(floored_epoch))
