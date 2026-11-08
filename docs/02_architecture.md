# 02 · Architecture

```
 qih_telecom_synthetic_v1 (CSV, read-only reference)
        │  scripts/upload → Databricks Volume
        ▼
 ┌──────────────────────── Databricks (Unity Catalog) ────────────────────────┐
 │ nih_bronze  → raw CSV as tables (18) + reference (5)                        │
 │ nih_silver  → typed, UTC-normalised, deduped, gap-flagged                   │
 │ nih_gold    → analysis-ready views: site/ring health, CSR software as-of,   │
 │               incident timelines, KPI marts for Power BI                    │
 │ nih_eval    → answer key (agents have NO grant)                             │
 │ SQL warehouse  ·  (optional) Vector Search index for knowledge vault        │
 └──────────────┬──────────────────────────────────────┬──────────────────────┘
                │ DirectQuery                           │ databricks-sql-connector
                ▼                                       ▼
   Power BI semantic model + reports          FastAPI backend (Python package `nih`)
   (PPU workspace, auto page refresh)          ├─ tools/   as_of-safe evidence functions
                │                               ├─ rag/     knowledge vault retrieval
                │ powerbi-client-react          ├─ agents/  LangGraph supervisor + domain agents
                │ (Aad token via MSAL)          ├─ api/     REST + SSE (agent trace stream)
                ▼                               └─ replay/  simulated network clock / streamer
   ┌──────────────── Next.js portal "Network Intelligence Hub" ────────────────┐
   │ Overview · BI Dashboards · Root Cause AI · Ask the Network · Knowledge ·  │
   │ Replay/Settings                                                           │
   └───────────────────────────────────────────────────────────────────────────┘
```

## Components
| Component | Tech | Notes |
|---|---|---|
| Data platform | Databricks UC, SQL warehouse | Main source. Catalog name from env `DATABRICKS_CATALOG`. |
| Offline fallback | DuckDB over the same silver/gold logic | Same tool interface, switched by `NIH_DATA_BACKEND=databricks\|duckdb`. |
| Agents | LangGraph + LangChain, OpenAI | Model name from env; provider-agnostic wrapper. |
| RAG | Chunked Markdown vault; embeddings (OpenAI); Databricks Vector Search or local Chroma | Cite doc_id + section. |
| API | FastAPI, pydantic v2, SSE | `/incidents`, `/rca/run` (stream), `/ask`, `/kb/search`, `/overview`, `/replay/clock`, `/powerbi/config`. |
| Frontend | Next.js App Router, TS strict, Tailwind, shadcn/ui, ECharts, React Flow, map | Layout follows the reference admin template: left sidebar, KPI cards, charts, tables. |
| BI | Power BI PPU, DirectQuery to Databricks, auto page refresh | Embed for your organization; presenter signs in (MSAL); token type Aad. |

## Agent design (LangGraph)
- **Supervisor / triage**: reads the question, incident and as_of; classifies with `reference/taxonomy.csv`; dispatches agents.
- **Domain agents** (from the taxonomy `routed_to_agent` column): `ran_agent`, `transport_agent`, `change_agent`,
  `power_weather_agent`, `event_context_agent`, `core_agent`.
- **knowledge_agent**: RAG over the vault (release notes, MOPs, post-mortems).
- **hypothesis_ranker**: merges evidence, scores hypotheses, explicitly tests red herrings / look-alikes.
- **action_arbiter**: maps the root cause to `action_catalog`, checks preconditions **deterministically**
  (e.g. steering needs target backhaul < 60%, no transport alarms), and outputs the action plus approval required.
- **report_writer**: produces the RCA report (summary, timeline, evidence with citations, impact, action).
- Shared state: incident, as_of, evidence[], hypotheses[], trace[]. Every step is streamed to the UI.

## Key cross-cutting rules
`as_of` filtering in every tool · UTC vs local normalisation · read-only SQL · eval schema isolated ·
cached runs for demo · provider-swappable LLM.

## Data layer (M3-A)

`backend/src/nih/data/` is the only code that talks to Databricks/DuckDB. `base.py` defines the
`DataBackend` protocol (`query(sql, params)`, `table(logical_name)`, `close()`) plus the
`assert_read_only` guard every backend's `query()` runs first (single `SELECT`/`WITH` only).
`tables.py` maps logical names (e.g. `"fact_alarms"`) to physical `(schema, table)` pairs — the one
place that decides what exists; it has no `nih_eval` entry, enforced by a test that scans both the
map and the module's own source text. `databricks.py` authenticates via the Databricks SDK's OAuth
`Config(profile="CD_Cluster")` by default (an optional PAT fallback exists via `databricks_token`).
`duckdb_backend.py` serves the same logical names from exported parquet views
(`data/parquet/<schema>/<table>.parquet`, via `scripts/export_gold_parquet.py` / `just
export-parquet`) or, for unit tests, directly from in-memory DataFrames
(`DuckDBBackend.from_dataframes`). `dialect.py` is the one place that reconciles the two backends'
bind-parameter syntax (`:name` vs DuckDB's `$name`) and builds portable `IN (...)` clauses; tool SQL
never writes `INTERVAL` arithmetic (computed in Python instead) or Spark-only `date()`/`hour()`.
`cache.py` is a hand-rolled LRU+TTL cache (`CachingBackend`) that `factory.get_backend()` wraps
around either concrete backend when `Settings.query_cache_enabled` is true (off in tests).

## Tools layer (M3-A)

`backend/src/nih/tools/` is the **only** way the M5 agents see data. `evidence.py` defines the
`Evidence`/`ToolResult` contract (every tool returns `ToolResult`, never raises for "no data" —
`nih.data.errors.DataUnavailableError` is caught and converted to an empty result with a warning;
`QueryNotAllowedError`/`LeakageGuardError` always propagate). `asof.py` is the single leakage-safety
module every domain tool imports — one function per visibility rule in `docs/05_data_plan.md`'s
table (SQL `WHERE`-fragment builders plus post-fetch pandas masking for ticket/change/dispatch
future-field masking and work-note trimming) — no domain tool re-implements a rule locally. Seven
domain modules (`network`, `transport`, `alarms`, `changes`, `topology`, `context`, `impact`) each
expose typed, `as_of`-safe functions; `registry.py` lists every one as a `ToolSpec` (name,
LLM-facing description, pydantic args model, handler) for M5's LangGraph/LangChain binding. Full
tool-by-tool reference: `docs/tools_catalog.md`.

## Query library — "Ask the Network" (M3-B)

`tools/queries/query_library.yaml` + `tools/query_library.py` is the one SQL surface the
natural-language "Ask the Network" feature may ever run: 20 fixed templates (`Q01`-`Q20`, ported from
`reference/query_library.csv`), each with a pydantic model built once at load time
(`pydantic.create_model(..., extra="forbid")`) from the template's typed `params`, so an unknown or
ill-typed parameter is rejected before any SQL runs. A template's SQL uses bare logical table names
(resolved via `backend.table()`, same as every M3-A tool) plus two declarative tokens:
`{{AS_OF:<rule_key>}}` (expands to one of `asof.py`'s existing WHERE-fragments — no new leakage rule
is ever invented here) and `{{IN:<param>:<column>}}` (a portable `IN (...)` clause). Derived window
parameters (a 7-day lookback, "today", etc.) are computed in Python from three generic `kind`s
(`offset`/`day_start`/`day_end`), never SQL `INTERVAL`. `run_query_template(query_id, params, as_of)`
validates, binds, and runs through the same read-only guard as every other tool, returning a cited
`ToolResult`. Each template is also registered individually in `nih.tools.registry` (generated
directly from the YAML, so the registry can never drift from the approved set).

## Action-precondition checker (M3-B)

`tools/actions.py` is the demo's core safety mechanism: whether a catalogued action
(`reference/action_catalog.csv`) is eligible against specific targets is a deterministic, named,
testable set of checks — never an LLM's opinion. One `_check_<action_id>` function per action builds
a `list[PreconditionCheck]` (`rule_text`, `observed_value`, `threshold`, `passed`, `evidence_id`),
reusing M3-A's evidence tools for every underlying fact. `check_action(action_id, targets, as_of)`
returns the full `ActionAssessment` (eligible/not, failed checks, warnings, info, plus the catalog's
risk tier/approval/blast-radius/verification/rollback); `rank_actions(root_cause_l3, targets, as_of)`
assesses every plausible candidate for a taxonomy L3 failure mode, ordered by risk tier — this is
what deterministically rejects traffic steering onto an already-defective ring (confirmed against
real data: RS-02's steering scenario fails on PRB, backhaul, and open-alarm checks simultaneously).

## Anomaly / incident detection (M3-B)

`tools/detect.py` turns raw KPI drift into something worth investigating before a root cause is
known. `detect_anomalies(as_of, lookback_minutes=60)` runs one set-based query per grain
(site/cell/CSR) comparing current KPIs against absolute health thresholds *and* a same-hour-of-day
7-day baseline median (`PERCENTILE_CONT`, as_of-safe throughout). `group_incidents(anomalies, as_of)`
clusters by ring into candidate incidents, deliberately classifying a ring with only `severity="info"`
signals (high PRB, or queue-drops/CRC-errors with no accompanying real-fault signal) as
`informational`, not an incident — confirmed against real data that `out_queue_drops`/`in_crc_errors`
legitimately spike 3-20× baseline under expected event load with no underlying fault, so they can
never trigger an incident standalone. Two signals are deliberately **generic** rather than tied to one
incident's exact symptom, so each catches a whole failure-mode family: `thp_degradation_pct` (any
site-wide throughput collapse at comparable-or-lower load, e.g. thermal throttling) and
`traffic_drop_with_alarm` (any cell traffic collapse co-occurring with a physical equipment/
environment alarm on the same site, e.g. antenna misalignment). When real anomalies span
`MARKET_WIDE_RING_THRESHOLD`+ rings at the same `as_of` snapshot — a core-domain fault showing up as
the same symptom network-wide, not a ring-local one — `group_incidents` merges every ring-scoped
incident into a single `scope="market"` incident and attaches any active CORE alarm
(`alarms.get_core_alarms`, a new tool scoped to `ne_type='CORE'` elements that have no site/ring) as
`core_evidence`. `tests/eval/detection_report.py` — the only code in the repo permitted to read
`qih_telecom_synthetic_v1/eval/` — scores this pair's recall against all 15 ground-truth incidents:
13/13 real-fault incidents detected, with both negative-control incidents (expected event load; mains
failure with no service impact) correctly producing no incident (`just detection-report`).
