"""Named domain constants shared across `nih.tools` and `nih.data`.

Where this sits in the flow:
    [this module] -> nih.tools.* (thresholds, lookback windows) and
    nih.data.duckdb_backend / scripts/export_gold_parquet.py (schema-prefix
    stripping).

What it does:
    Collects every magic number used by the as_of-safe evidence tools in one
    place, each with a one-line comment citing where the value comes from, per
    the coding-standards skill's "no magic numbers" rule.

Key domain notes:
    - MARKET_UTC_OFFSET_HOURS mirrors the same constant in
      `databricks/notebooks/_transforms.py` (PySpark runtime). The two can't
      share a Python import across those execution environments, so this is a
      deliberate, documented duplication -- keep both in sync if the market or
      date range ever changes.
"""

from __future__ import annotations

# fm_alarms is the only UTC-native table; every other silver/gold table is
# local EDT. local = utc - 4h, utc = local + 4h. See docs/05_data_plan.md and
# databricks/notebooks/_transforms.py (same constant, PySpark runtime).
MARKET_UTC_OFFSET_HOURS = -4

# Evidence.rows cap (M3 task spec, tools/evidence.py section).
MAX_EVIDENCE_ROWS = 50

# compare_rings default "comparable utilisation" band, in percentage points
# (M3 task spec, tools/transport.py section).
UTIL_BAND_PP_DEFAULT = 10.0

# compare_rings verdict heuristic: ring A's mean loss must be at least this
# many times ring B's mean loss (or vice versa) to call the divergence
# "supports" a non-capacity, router-specific cause. Confirmed against real
# hero data (R3 mean loss 2.93% vs R4 0.01% at comparable utilisation).
RING_LOSS_DIVERGENCE_RATIO = 5.0

# compare_rings verdict floor: a ratio alone can flag pure noise at tiny
# magnitudes (e.g. 0.003% vs 0.0005% is a 6x "divergence" that means
# nothing). The worse ring's mean loss must also be at/above this absolute
# floor before the ratio is trusted. Sourced from
# qih_telecom_synthetic_v1/reference/action_catalog.csv's ACT-CSR-RB-01
# verification step ("Queue drops < 0.05% ... within 30 min of reload") --
# the dataset's own definition of "healthy" transport loss.
DEGRADED_LOSS_FLOOR_PCT = 0.05

# ACT-STEER-01 precondition thresholds (qih_telecom_synthetic_v1/reference/
# action_catalog.csv: "Target neighbours PRB < 70% AND target sites'
# backhaul utilisation < 60% AND no open transport alarms on target CSRs").
NEIGHBOR_HEADROOM_PRB_PCT = 70.0
NEIGHBOR_HEADROOM_BACKHAUL_PCT = 60.0

# get_recent_changes default lookback window (M3 task spec:
# "get_recent_changes(site_ids|ring_ids, as_of, lookback_days=7)").
DEFAULT_CHANGES_LOOKBACK_DAYS = 7

# Default lookback window for get_site_kpis/get_cell_kpis when no explicit
# TimeWindow is given.
DEFAULT_KPI_WINDOW_HOURS = 1.0

# Default lookback window for get_csr_transport/compare_rings/
# get_active_alarms/alarm_storm_summary/get_events/get_weather_alerts/
# get_care_contacts when no explicit TimeWindow is given.
DEFAULT_EVIDENCE_WINDOW_HOURS = 4.0

# fm_alarms.ne_type vocabulary for power/environment alarms -- confirmed
# directly against the raw bronze CSV (qih_telecom_synthetic_v1/bronze/
# fm_alarms.csv): {CSR, AGG, CORE, RAN_NODE, SITE_POWER, SITE_ENV}.
POWER_ALARM_NE_TYPE = "SITE_POWER"
ENV_ALARM_NE_TYPE = "SITE_ENV"

# Schema name prefix stripped to build the "schema_short" path segment used
# by DuckDBBackend and scripts/export_gold_parquet.py, e.g. "nih_gold" ->
# "gold" -> data/parquet/gold/<table>.parquet.
SCHEMA_NAME_PREFIX = "nih_"
