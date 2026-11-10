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
| RAG | Chunked Markdown vault; hybrid BM25 + Azure OpenAI embeddings, pure Python/numpy (M4) | Cite doc_id + section. Databricks Vector Search is the scale-up path (ADR 0002). |
| API | FastAPI, pydantic v2, SSE | `/incidents`, `/rca/run` (stream), `/ask`, `/kb/search`, `/overview`, `/replay/clock`, `/powerbi/config`. |
| Frontend | Next.js App Router, TS strict, Tailwind, shadcn/ui, ECharts, React Flow, map | Layout follows the reference admin template: left sidebar, KPI cards, charts, tables. |
| BI | Power BI PPU, DirectQuery to Databricks, auto page refresh | Embed for your organization; presenter signs in (MSAL); token type Aad. |

## Agent design (LangGraph) — M5-A

`backend/src/nih/agents/` is a LangGraph 1.x `StateGraph` over `InvestigationState`
(`request`, `triage`, `assignments`, `evidence: dict[evidence_id, Evidence]`, `findings[]`,
`hypotheses[]`, `action_assessments[]`, `recommended_action_id`, `action_rationale`, `report`,
`trace[]`, `errors[]`). Actual compiled graph (`nih.agents.graph.build_graph()`):

```mermaid
graph TD
    START([START]) --> supervisor

    supervisor -->|Send, parallel fan-out| ran_agent
    supervisor -->|Send, parallel fan-out| transport_agent
    supervisor -->|Send, parallel fan-out| change_agent
    supervisor -->|Send, parallel fan-out| power_weather_agent
    supervisor -->|Send, parallel fan-out| event_context_agent
    supervisor -->|Send, parallel fan-out| core_agent
    supervisor -->|Send, parallel fan-out| knowledge_agent
    supervisor -->|no incident detected| hypothesis_ranker

    ran_agent --> hypothesis_ranker
    transport_agent --> hypothesis_ranker
    change_agent --> hypothesis_ranker
    power_weather_agent --> hypothesis_ranker
    event_context_agent --> hypothesis_ranker
    core_agent --> hypothesis_ranker
    knowledge_agent --> hypothesis_ranker

    hypothesis_ranker --> action_arbiter --> report_writer --> END([END])
```

- **supervisor** (`nodes/supervisor.py`): if no incident was given, calls `detect_anomalies`/
  `group_incidents` directly in Python (never an LLM tool); classifies the candidate incident against
  `reference/taxonomy.csv` via one structured-output call (`DispatchDecision`); then
  **deterministically corrects** the LLM's proposed dispatch list — forces in the agent the taxonomy
  maps the chosen L3 to, forces in every agent `_SIGNAL_TO_AGENTS` maps the incident's own detected
  `top_symptoms` to (the raw anomaly signal, not a guess, so a plausible-but-wrong first classification
  like "expected event load" can't silently starve `transport_agent`/`change_agent` of a dispatch),
  and always forces in `knowledge_agent` + `event_context_agent` for any real incident.
- **Specialists** (`ran_agent`, `transport_agent`, `change_agent`, `power_weather_agent`,
  `event_context_agent`, `core_agent`, `knowledge_agent`): dispatched in parallel via `Send`, each a
  thin wrapper around the shared `nodes/_specialist_base.run_specialist` engine — Phase 1 is a manual,
  budget-capped (`MAX_TOOL_CALLS_PER_AGENT=6`) `bind_tools` loop over its own
  `tooling.AGENT_TOOL_ALLOWLIST` entry; Phase 2 is one `with_structured_output(SpecialistFindings)`
  call extracting cited `Finding`s from the turn's transcript (two LLM calls, not one —
  `with_structured_output` cannot share one model instance with an open-ended tool-calling loop in the
  installed langchain-openai version). Each tool's `as_of` field is stripped from the LLM-facing
  schema and bound via closure (`tooling._strip_as_of`/`_make_handler`) — the LLM cannot see or
  override the replay clock; a scripted payload that still includes `as_of` fails pydantic validation
  before the handler runs. A specialist's exception degrades to one `AgentError` + empty findings, it
  never crashes the graph.
- **hypothesis_ranker** (`nodes/hypothesis_ranker.py`): one structured-output call merges every
  specialist's findings into ranked `Hypothesis` candidates, explicitly testing and dismissing
  plausible alternatives (red herrings) with a reason; `nih.agents.validators.drop_uncited_claims`
  then drops/trims any hypothesis whose cited evidence_ids don't actually resolve against
  `state.evidence`.
- **action_arbiter** (`nodes/action_arbiter.py`): **fully deterministic** — `nih.tools.actions.
  rank_actions(top_hypothesis.l3_failure_mode, targets, as_of)` is the only source of truth for
  eligibility; the arbiter prefers the lowest-risk-tier eligible **non-monitor** action (never a naive
  "take the top of `rank_actions`", which would always be the always-eligible, risk-tier-0
  `ACT-MONITOR-01`), falling back to monitor-only when nothing else is eligible. Actions are also
  assessed for every **dismissed** alternative hypothesis, so an "obvious" wrong fix (e.g.
  `ACT-STEER-01` for a congestion look-alike) still shows up, correctly rejected, in the final report.
  The LLM is invoked only to narrate *why* the already-eligible recommendation makes sense — it never
  sees or can alter `eligible`.
- **report_writer** (`nodes/report_writer.py`): one structured-output call for narrative-only fields
  (summary, propagation timeline, customer impact); the evidence table, red herrings, and
  recommended/rejected actions are a pure, deterministic projection of state already computed upstream.
  Markdown is rendered without any further LLM call.
- **Trace**: every node/tool call emits a `TraceEvent` (`nih.agents.trace.append_trace`) into both the
  node's own returned `trace` list (the authoritative record, merged via `InvestigationState.trace`'s
  reducer) and, best-effort, LangGraph's live stream writer (`stream_mode="custom"`) — the same shape
  M6's SSE endpoint forwards unchanged. `nih.agents.graph.run_investigation`/`stream_investigation`
  are the public entrypoints; `scripts/run_rca.py` (`just rca`) drives both.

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
`base.py`'s `normalize_timezone_columns` (M4) is run by both backends' `query()` before returning: a
connector/warehouse that tags a TIMESTAMP column with a timezone (confirmed: Databricks' Arrow result
format tags every TIMESTAMP column "Etc/UTC") must never leak a tz-aware value into a tool, since every
`*_local`/`*_utc` column in this dataset is a naive wall-clock value by convention and `nih.tools.asof`
compares against naive datetimes throughout.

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

## Knowledge vault RAG (M4)

`backend/src/nih/rag/chunker.py` splits each of the 12 `knowledge_vault/*.md` documents by heading
(`#`/`##`/`###`, 48 chunks total across the real corpus), keeping the H2/H3 heading chain as
`section_path`; a Markdown table's rows become one chunk each, header repeated (KV-001's "Known
issues" table yields a standalone `5. Known issues > KI-7712` chunk with the full buffer-exhaustion
workaround text). `chunk_search_text` (title + section_path + body) is what actually gets embedded
and BM25-scored, not the bare body — confirmed against the real index that bare-body BM25 misses a
query naming a heading or document the body never repeats verbatim (e.g. "preconditions for traffic
steering" against KV-006's Preconditions section, whose bullet list never contains the word
"preconditions"). `scripts/build_kb_index.py` (`just build-kb`) reads the vault read-only, embeds via
`nih.llm.factory.get_embedder()` (Azure OpenAI `text-embedding-3-small`, batched, cached by
`content_hash` so unchanged chunks are never re-embedded), and writes both
`data/kb/kb_chunks.parquet` (gitignored) and the Delta table `nih_reference.kb_chunks` — the one
write the backend makes, via its own short-lived `databricks-sql-connector` connection, never through
`nih.data`'s read-only-guarded path.

`backend/src/nih/rag/retriever.py` is pure Python/numpy hybrid search over the parquet in memory: a
hand-rolled BM25 (Okapi, `BM25_K1`/`BM25_B`) with a tokenizer that keeps hyphenated/dotted ids as
single tokens (`ki-7712`, `7.5.0`, `sb-highload`), plus embedding cosine similarity when available,
fused by reciprocal rank fusion (`RRF_K`). If no embedder is configured, the index has no embeddings,
or the live embedding call fails, retrieval falls back to BM25-only with a warning — no vector
database at this corpus size (~1.5k words); `docs/adr/0002-rag-design.md` covers Databricks Vector
Search as the scale-up path. `nih.tools.asof.kb_doc_visible(doc_date, as_of)` is the vault's one
visibility rule — date-granularity, since `doc_date` carries no time-of-day — applied before scoring,
never after. `nih.tools.knowledge.search_knowledge`/`get_document` wrap `retrieve` in the same
`Evidence`/`ToolResult` contract as every other tool. Confirmed against the real, fully-embedded
index: the primary scenario query ("packet loss and queue drops under heavy load after router upgrade to 7.5.0")
at `as_of = 2026-10-30 19:15` returns the KI-7712 chunk rank 2 and KV-004 rank 3; at `as_of =
2026-10-18`, KV-001 (published 19 Oct) is absent from the results entirely. Across the labelled set in
`backend/tests/data/kb_queries.yaml`: hit@1 = 5/6, hit@3 = 6/6, hit@5 = 6/6.
