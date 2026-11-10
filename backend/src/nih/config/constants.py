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
# primary scenario data (R3 mean loss 2.93% vs R4 0.01% at comparable utilisation).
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

# --- M3-B: query_library.py (Q15 "did utilisation reach this level before") ---
# qih_telecom_synthetic_v1/reference/query_library.csv's Q15 SQL hardcodes
# "HAVING max_util > 70" -- promoted to a named constant on the port.
Q15_HISTORICAL_UTIL_THRESHOLD_PCT = 70.0

# --- M3-B: tools/actions.py (action_catalog.csv preconditions) ---
# ACT-STEER-01 blast_radius_limit ("<= 6 cells").
STEER_01_BLAST_RADIUS_CELLS = 6
# ACT-CSR-RB-01 / ACT-CSR-QOS-01 batch limit ("<= 12 CSRs" / "<= 12 CSRs per batch").
CSR_BATCH_LIMIT = 12
# ACT-CSR-QOS-01 precondition: "Build 7.5.0; ... vendor-approved workaround for KI-7712".
CSR_QOS_01_REQUIRED_BUILD = "7.5.0"
# ACT-RAN-REVERT-01 precondition: "Change in last 72 h on affected cells".
RAN_REVERT_01_LOOKBACK_DAYS = 3
# ACT-CAP-TEMP-01 precondition: "forecast PRB > 95% for > 1 h" -- no forecast table
# exists (confirmed in M3-A), so observed PRB is used as a documented substitute.
CAP_TEMP_01_PRB_THRESHOLD_PCT = 95.0
# ACT-CELL-RST-01 precondition: "No traffic on cell" -- near-zero, not exactly 0,
# since a cell can carry trace background signalling traffic.
CELL_RST_01_NEAR_ZERO_VOLUME_GB = 0.05

# "Avoid peak unless impact is ongoing" (ACT-CSR-RB-01) has no clock hours in the
# catalog -- chosen to bracket the primary scenario's 18:30-23:30 evening-event impact window
# (docs/01_plan.md, ground_truth_incidents.csv INC-1016). A documented assumption,
# not a sourced number -- see the M3-B plan's "Flagged" section.
BUSY_HOUR_START = 17
BUSY_HOUR_END = 23

# fm_alarms.probable_cause groupings used by ACT-CELL-RST-01 / ACT-DISPATCH-01 /
# ACT-CORE-ESC-01 to tell a hardware/power cause from a software/capacity one.
# Reverse-engineered from the raw vocabulary confirmed in M3-A (fm_alarms.csv),
# not stated in any data dictionary -- a documented judgment call.
HARDWARE_ALARM_CAUSES = frozenset(
    {
        "equipmentAlarm",
        "equipmentMalfunction",
        "fanFailure",
        "transmitterFailure",
        "lossOfSignal",
        "enclosureDoorOpen",
        "degradedSignal",
    }
)
POWER_ALARM_CAUSES = frozenset({"powerProblem"})
# fm_alarms.specific_problem values indicating a site is currently on battery
# power (ACT-GEN-01's "mains failure" precondition) -- confirmed vocabulary
# from the raw bronze CSV (also used by Q08 in query_library.csv).
ON_BATTERY_SPECIFIC_PROBLEMS = frozenset(
    {"Mains failure", "Running on battery", "Battery low voltage"}
)

# --- M3-B: tools/detect.py (anomaly detection thresholds) ---
# Healthy rule-of-thumb ranges per kpi_definitions.csv / the telecom-network-
# analytics skill (RRC/E-RAB setup >99%, HO success >98%, drop rate <1%,
# availability >99.9%).
SESS_DROP_RATE_HEALTHY_PCT = 1.0
HO_SR_HEALTHY_PCT = 98.0
RRC_SR_HEALTHY_PCT = 99.0
CELL_AVAIL_HEALTHY_PCT = 99.9
# Sleeping cell: traffic volume below this fraction of the same-hour 7-day
# baseline median, at 100% availability and no alarms (M3-B task spec).
SLEEPING_CELL_VOLUME_RATIO = 0.10
# UL noise rise: no explicit number in kpi_definitions.csv ("TDD sync loss
# raises this sharply") -- a telecom rule-of-thumb assumption, flagged in the
# M3-B plan for review.
UL_NOISE_RISE_HEALTHY_DB = 6.0
# detect_anomalies default lookback window (M3-B task spec default).
DEFAULT_DETECTION_LOOKBACK_MINUTES = 60
# Same-hour baseline lookback for detect_anomalies (M3-B task spec: "a
# same-hour baseline from the previous 7 days").
DETECTION_BASELINE_LOOKBACK_DAYS = 7
# High-PRB-alone ("looks like capacity but nothing is actually wrong") floor --
# below this, high utilisation isn't even worth flagging as informational.
HIGH_PRB_INFORMATIONAL_THRESHOLD_PCT = 85.0

# out_queue_drops/in_crc_errors are never exactly zero in normal operation
# (background noise); flag only when the current window's total is this many
# times the same-hour 7-day baseline median (not merely "nonzero").
TRANSPORT_COUNTER_ANOMALY_MULTIPLIER = 3.0

# --- M3-B follow-up: detect.py market-wide / generic degradation signals ---
# A core-domain fault (e.g. AMF overload) shows up as the *same* per-site KPI
# anomaly spread across most of the market rather than one ring -- confirmed
# against real data (INC-1010, 19-Oct 08:30-09:00: rrc_setup_sr_pct anomalies
# land on all 5 of 5 rings simultaneously). >=3 of the network's 5 rings
# sharing anomalies at the same as_of is treated as "market-wide", not a
# simple majority tuned to the observed 5/5 -- a documented judgment call.
MARKET_WIDE_RING_THRESHOLD = 3

# Generic throughput-degradation signal (catches HVAC/thermal throttling,
# INC-1011, which has no availability/drop-rate symptom -- only a throughput
# drop). 35% is a telecom rule-of-thumb floor for "materially degraded user
# throughput", not tuned to INC-1011's observed ~40% drop.
THP_DROP_RATIO = 0.35
# "at comparable or lower load" guard: a throughput drop fully explained by
# *higher* PRB utilisation (more users sharing the same capacity) is normal
# capacity behaviour, not a fault. This many percentage points of PRB
# headroom above the baseline still counts as "comparable" (noise
# tolerance) -- a documented judgment call, not a sourced number.
THP_LOAD_COMPARABLE_TOLERANCE_PCT = 5.0

# Generic traffic-drop-with-alarm signal (catches antenna misalignment /
# physical damage, INC-1005, whose ~55% volume drop is below the sleeping-
# cell ratio's near-total-collapse threshold). 40% is a telecom rule-of-
# thumb floor for "materially reduced traffic", not tuned to INC-1005's
# observed ~55% drop.
VOLUME_DROP_RATIO = 0.40
# fm_alarms.probable_cause values confirmed (direct query against
# nih_gold.fact_alarms) to represent a physical equipment/environment fault
# -- VSWR ("transmitterFailure"), HVAC ("heatingVentCoolingSystemProblem"),
# cabinet/radio temperature ("temperatureUnacceptable"), plus the existing
# hardware-fault vocabulary from HARDWARE_ALARM_CAUSES. Distinct from
# POWER_ALARM_CAUSES (mains/battery) and software/capacity causes.
TRAFFIC_DROP_ALARM_CAUSES = HARDWARE_ALARM_CAUSES | frozenset(
    {"heatingVentCoolingSystemProblem", "temperatureUnacceptable"}
)

# --- M4: nih.llm.factory (chat model / embedder client resilience) ---
LLM_MAX_RETRIES = 3
LLM_TIMEOUT_SECONDS = 60.0
EMBEDDING_MAX_RETRIES = 3
EMBEDDING_TIMEOUT_SECONDS = 30.0
# Deliberately much shorter than LLM_TIMEOUT_SECONDS (used for real generation
# calls): GET /health is polled by the UI and must stay fast even when the
# provider is unreachable, so a slow/hanging health check doesn't itself
# make the portal feel broken.
HEALTH_CHECK_TIMEOUT_SECONDS = 3.0
# Azure OpenAI embeddings endpoint request batch size -- small because the
# whole corpus is ~1.5k words / a few dozen chunks (M4 task spec).
EMBEDDING_BATCH_SIZE = 16

# --- M4: nih.rag (knowledge vault chunking, build, retrieval) ---
# scripts/build_kb_index.py output (gitignored; see Settings.kb_index_dir).
KB_CHUNKS_FILENAME = "kb_chunks.parquet"
# Delta table scripts/build_kb_index.py writes to, mirroring the other
# nih_reference tables (taxonomy, action_catalog, kpi_definitions).
KB_CHUNKS_SCHEMA = "nih_reference"
KB_CHUNKS_TABLE = "kb_chunks"
# Staging path for the parquet upload that CREATE OR REPLACE TABLE reads from:
# a subfolder of the existing nih_reference.kb_docs volume (created by
# databricks/notebooks/00_setup_schemas_volumes.py) -- no new volume needed.
# See nih.data.tables's note: this write is script-local, not a nih.data path.
KB_CHUNKS_VOLUME_PATH = "nih_reference/kb_docs/_build"

# BM25 (Okapi) term-frequency saturation and length-normalisation constants --
# standard literature defaults (Robertson/Sparck Jones), not tuned to this
# corpus; reasonable at any corpus size.
BM25_K1 = 1.5
BM25_B = 0.75
# Reciprocal rank fusion's rank-offset constant -- the common default from the
# original Cormack/Clarke/Buettcher RRF paper, chosen to not over-weight rank 1
# of either ranking at this corpus's tiny scale (dozens of chunks, not millions).
RRF_K = 60
# search_knowledge default result count (M4 task spec).
KB_DEFAULT_TOP_K = 5

# --- M5: nih.agents (LangGraph multi-agent RCA team) ---
# Per-specialist tool-calling loop budget (M5-A task spec: "e.g. 6"). Caps
# runaway tool use and bounds worst-case latency/cost per investigation.
MAX_TOOL_CALLS_PER_AGENT = 6

# --- M5-B: tighter per-agent budget overrides (speed) ---
# event_context/power_weather/core/knowledge each have a narrower allow-list
# (2-3 tools) than ran/transport/change (6-7 tools) and need fewer calls in
# practice -- `MAX_TOOL_CALLS_PER_AGENT` stays the default for the latter.
AGENT_TOOL_BUDGET: dict[str, int] = {
    "event_context_agent": 4,
    "power_weather_agent": 4,
    "core_agent": 4,
    "knowledge_agent": 4,
}

# --- M5-B: hypothesis_ranker self-consistency (task spec default: 3) ---
RANKER_SELF_CONSISTENCY_K = 3

# --- Manager-review pass: discriminators.py matching_known_issue ---
# nih.rag.retriever's reciprocal-rank-fusion score has no fixed 0-1 scale: with
# RRF_K=60 and up to two rankings (BM25 + embedding), a rank-1-in-both hit
# scores ~2/61=0.033, and a hit ranked ~40th in a single ranking (this corpus's
# rough size) still scores ~1/100=0.01. This floor only needs to exclude a
# chunk the retriever itself ranked near the bottom of a single ranking --
# not a sourced number, a documented judgment call tuned to RRF_K and this
# corpus's size (flag for re-tuning if the corpus grows by an order of
# magnitude).
KB_DISCRIMINATOR_RELEVANCE_FLOOR = 0.01

# --- M6: nih.tools.overview (Overview page KPI cards / site map status colour) ---
# A site is "critical" on the map/KPI cards when it has an active critical
# alarm, or its transport loss is well above the healthy floor -- 10x
# DEGRADED_LOSS_FLOOR_PCT (0.05%), i.e. >=0.5%, a judgment call for overview
# colouring rather than a sourced threshold (the primary scenario's R3 venue CSRs peak at
# 2.7-4.3%, comfortably inside this band).
SITE_HEALTH_CRITICAL_LOSS_MULTIPLIER = 10.0
# "Degraded" (amber): any active alarm (major/minor/warning, no critical) or
# loss above the healthy floor but below the critical band above.
SITE_HEALTH_DEGRADED_LOSS_MULTIPLIER = 1.0
# Session-drop-rate critical band: 3x SESS_DROP_RATE_HEALTHY_PCT's 1% floor.
SITE_HEALTH_CRITICAL_DROP_MULTIPLIER = 3.0

# --- M6: nih.api.routers.rca (GET /api/rca/cached/{name} replay timing) ---
# A saved run's real inter-event gaps are replayed capped to this range, so a
# multi-minute real LLM gap doesn't stall the demo and a near-zero gap still
# reads as a live, non-instant trace (demo-safety convenience, not a sourced
# number).
CACHED_REPLAY_MIN_GAP_SECONDS = 0.15
CACHED_REPLAY_MAX_GAP_SECONDS = 1.5

# --- Ask the Network: list_incident_history (tt_tickets.priority vocabulary) ---
# tt_tickets.priority is always one of P1-P4 (confirmed against the raw bronze
# CSV) -- P1 critical ... P4 low, per the taxonomy's own severity convention.
TICKET_PRIORITY_SEVERITY: dict[str, str] = {
    "P1": "critical",
    "P2": "high",
    "P3": "medium",
    "P4": "low",
}
# Rank used to pick the *worst* priority across a parent/duplicate ticket
# group (lower number = more severe); an unrecognised value sorts last.
TICKET_PRIORITY_RANK: dict[str, int] = {"P1": 1, "P2": 2, "P3": 3, "P4": 4}

# --- M5-B: action_arbiter severity-aware recommendation ---
# A weak/precursor signal (incident severity "warning", not "critical") with
# a top-hypothesis confidence below this threshold recommends ACT-MONITOR-01
# (+ a risk flag naming the real fix) even if a riskier action is technically
# eligible -- RS-03-shaped "catch it early" questions, a judgment call this
# arbiter documents rather than a sourced number.
WEAK_SIGNAL_CONFIDENCE_THRESHOLD = 0.6
