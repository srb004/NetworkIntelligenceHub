# 03 · Milestones

Rule: one milestone at a time. Each ends with tests and a checkpoint, then **stop for Bharath's go-ahead**.
Claude Code updates the Status column when a milestone completes.

| # | Milestone | PACE | Status |
|---|---|---|---|
| M0 | Context pack: CLAUDE.md, skills, docs, .gitignore | Plan | ✅ Done |
| M1 | Repo foundation: structure, tooling, config, git init | Construct (setup) | ✅ Done |
| M2 | Databricks data foundation: bronze → silver → gold + data-quality report | Analyze | ✅ Done |
| M3 | Data access layer + as_of-safe agent tools (Databricks + DuckDB fallback) | Construct | ✅ Done |
| M4 | Knowledge vault RAG | Construct | ✅ Done |
| M5 | LangGraph multi-agent RCA + eval harness (RS-01..RS-07) | Construct | ⏳ In progress (M5-A done) |
| M6 | FastAPI backend: REST + SSE agent stream + replay clock + Power BI config | Construct | ✅ Done |
| M7 | Portal shell + Overview + Root Cause AI pages | Construct | ✅ Done |
| M8 | Power BI: semantic model, report pages, embed in portal, replay streamer | Construct | ✅ Done (scoped down) |
| M9 | Ask the Network + Knowledge Base pages, polish | Construct | ✅ Done |
| M10 | Demo hardening: end-to-end dry run, cached runs, offline mode, demo script | Execute | ✅ Done |

## Acceptance criteria

**M1 Repo foundation**
- Folder layout as in CLAUDE.md §3; `.gitignore` protects the reference pack, zips, .env and data.
- `backend/` uv project (package `nih`), ruff + mypy + pytest configured, `nih.config` (pydantic-settings) and a logging setup.
- `frontend/` Next.js TS strict + Tailwind + shadcn/ui initialised (blank shell OK).
- `.env.example` with placeholder variable names only; `Makefile` or `justfile` with lint/test/run targets.
- `git init`, first commit **excluding** the reference pack (verify with `git status`). No push.

**M2 Databricks data foundation (Analyze)**
- Upload script/notebook: CSVs → UC Volume → `nih_bronze` (18 tables) + `nih_reference` (5); eval → `nih_eval`.
- Silver: typed, alarms converted to local + UTC columns, duplicates removed, late/missing data flagged.
- Gold views per `docs/05_data_plan.md`.
- Data-quality and EDA notebook: row counts vs README, gaps found, primary-scenario incident sanity charts (R3 vs R4 loss vs utilisation).

**M2-A ✅ (2026-11-07)** — Databricks Asset Bundle (`databricks/`) deployed to the `dev` target
against the shared `dbx_migration_poc` catalog. `00_setup_schemas_volumes` created the 5 `nih_*`
schemas and 3 volumes; raw files uploaded via `just upload-raw`; `01_bronze_load` loaded all 18
bronze tables, `02_reference_load` loaded 6 reference tables (including `kv_doc_index`),
`03_eval_load` loaded 3 eval tables into the isolated `nih_eval` schema — all with audit columns,
dictionary-sourced comments, and a row-count validation gate that matched on every table. Full
`00→01→02→03` job run confirmed green end to end.

**M2-B ✅ (2026-11-08)** — `nih_transform` job (`10_silver_inventory` → `13_silver_context` →
`20_gold_dimensions` → `22_gold_mart` → `30_data_quality_eda`) deployed and run green end to end
against `dbx_migration_poc`. Silver: typed, deduped (`fm_alarms` on `(ne_id, managed_object,
probable_cause, specific_problem, event_time_utc)` — `managed_object` had to be added to the key
after inspection showed 29 of 34 "duplicate" groups without it were actually distinct real alarms,
e.g. a site's AL/BL/CL cells all going out of service in the same second; with the corrected key
the duplicate rate is 6/1,198 = 0.50%, matching the README/generator exactly), gap-flagged
(`pm_gaps`: 1,243 random cell gaps ~0.3%, 163 Vendor-B EMS-outage cell gaps on 20 Oct, 330
transport-collector-outage link gaps on 25 Oct — no random transport gaps in this generated run).
Gold: `dim_site`/`dim_cell`/`topology_edges`, `fn_csr_sw_asof` SQL table function, 10 `fact_*`
tables (dense cell/link grids with a `NULL`-safe `is_gap` flag — verified by a DQ assertion that
gap rows never leak a non-NULL KPI or aggregate into a false 0%), and `mart_network_health_15m`.
DQ gate: 70/70 checks passed (row counts, key uniqueness, timezone sanity, gap patterns, no future
timestamps, gold KPI ranges — including an explicit `util_out_pct` ∈ [0, 110] bound, since egress
micro-bursts legitimately push utilisation above the shaped-rate denominator; confirmed max
104.36% — gap-null invariant). Primary scenario sanity confirmed: `fn_csr_sw_asof('2026-10-30 19:15:00')`
returns exactly the expected 14 CSRs on 7.5.0 (12 Riverside East + 2 Northgate pilots); ring-level
R3 vs R4 loss at comparable utilisation shows no divergence on 17 Oct (pre-upgrade), an early
R3-only signal on 28 Oct, and a clear R3-only spike on 30 Oct — but since `fact_ring_transport_15m`
is traffic-weighted across 6-9 CSRs per ring, it dilutes a single bad CSR's severity. The
per-CSR venue-proximate view (5-min grain, `30_data_quality_eda.py`) shows the real single-CSR
picture on 30 Oct: R3's venue CSRs (`CSR-MKC021/022/027/028`) peak at 2.7-4.3% loss at 87-104%
utilisation, while R4's venue CSRs stay at ≤0.05% loss even at 92-99% utilisation — `fact_*`
tables at link/site grain are the right evidence source for single-CSR fault severity, not the
ring-level mart (documented in `docs/data_dictionary_gold.md`). Liquid clustering via
`df.write...clusterBy(...)` worked directly on this DBR version — no `ALTER TABLE ... CLUSTER BY`
fallback was needed. M3 (as_of-safe agent tools) is next.

**M3 Tools layer**
- `nih.data` repository with Databricks and DuckDB backends behind one interface.
- Typed tools (pydantic in/out), all with `as_of`, read-only, returning evidence with citations.
- Query-library templates Q01–Q20 wrapped as safe parameterised tools.
- Unit tests prove no post-as_of leakage and that the primary scenario evidence is retrievable at 30 Oct 19:15.

**M3-A ✅ (2026-11-08)** — `nih.data` (`base`/`databricks`/`duckdb_backend`/`factory`/`tables`/
`dialect`/`cache`/`errors`) and `nih.tools` (`evidence`/`asof`/`network`/`transport`/`alarms`/
`changes`/`topology`/`context`/`impact`/`registry`) built and tested end to end against the real
`dbx_migration_poc` warehouse via the `CD_Cluster` OAuth profile (`databricks_sdk.core.Config`,
no token in any file). Settings' `databricks_catalog` field was corrected from a stale schema-name
default (`"nih_gold"`) to the real catalog (`dbx_migration_poc`); added `databricks_profile`/
`databricks_warehouse_id` with http_path auto-derivation, and a `databricks-sdk` dependency. Read-
only guard rejects anything but a single `SELECT`/`WITH`; `nih.data.tables.TABLE_MAP` has no
`nih_eval` entry (tested two ways). Portable SQL: tool SQL writes one `:name`-parameterised string
that works unchanged on Databricks SQL and DuckDB (`nih.data.dialect` rewrites `:name`→`$name` for
DuckDB only); `INTERVAL` arithmetic and Spark-only `date()`/`hour()` are avoided entirely rather than
adapted. `nih.tools.asof` centralises every leakage rule from `docs/05_data_plan.md` in one module —
notably `pm_cell_15min` (not the gold `fact_cell_kpi_15m`, which drops `file_received_ts_local`)
for the cell-PM late-arrival rule, and a work-notes trimmer that reconstructs each line's real
calendar day from the ticket's creation date plus any explicit "Mon DD" rollover prefix the
generator writes at midnight (confirmed against the real `TT-2600063` ticket), so a note written
after midnight the next day is excluded even though its bare time looks early. `get_neighbors_with_
headroom` directly evaluates all three `ACT-STEER-01` preconditions (neighbour PRB, serving CSR
backhaul, open transport alarm) in one call. 113 tests green (`just test`), including 7 integration
tests (`just test-integration`, real Databricks + a real `just export-parquet` DuckDB export) that
reproduce every primary scenario (INC-1016) leakage check named in the task brief and a DuckDB/Databricks parity
check over the same 5 calls — all passing on the first real run. `scripts/export_gold_parquet.py`
exports all 22 gold/silver/reference tables (1,591,534 rows) via DuckDB's own parquet writer (no new
`pyarrow` dependency), with `inventory_transport_nodes` exported on an explicit column list excluding
`sw_build_end_of_period`. Fixed a `.gitignore` gap found along the way: the `/data/` rule only
matched a repo-root `data/`, not `backend/data/` (where `parquet_dir` actually resolves given `just`'s
`cd backend && ...` convention) — widened to `data/` (any depth). M5 (LangGraph agents) is next.

**M3-B ✅ (2026-11-08)** — Query library, action-precondition checker, and anomaly detection, all
reusing M3-A's `DataBackend`/read-only guard/`asof.py`/`Evidence`/`registry.py` unchanged. **Query
library** (`tools/query_library.py` + `tools/queries/query_library.yaml`): 20 templates (`Q01`-`Q20`)
ported from `reference/query_library.csv` against gold/silver logical names, each with a pydantic
model built once at load time (`extra="forbid"`, rejects unknown/ill-typed params), `as_of` handling
via a small dispatch table into `asof.py` (no new leakage rule invented), and a Q16 leakage gap fixed
along the way (the original CSV's sleeping-cell baseline CTE had no as_of filter at all). **Action
checker** (`tools/actions.py`): one `_check_<action_id>` function per action building named,
testable `PreconditionCheck`s from M3-A tools; `check_action`/`rank_actions` confirmed against real
data — RS-02's steering scenario (30-Oct 21:15, `MKC021-AN`→`MKC025-AN`/`MKC027-AN`) correctly **not
eligible** (PRB 96.56% vs 70% threshold, backhaul 104.36% vs 60%, 3 open transport alarms, all fail;
blast radius 2/6 passes); primary scenario `ACT-CSR-RB-01`/`ACT-CSR-QOS-01` both eligible at 19:15 with a
busy-hour warning on the rollback; the INC-1007 look-alike correctly shows `ACT-CSR-RB-01` **not**
eligible on R5 (no prior build — R5 never received the 7.5.0 upgrade) while `ACT-PROV-TKT-01` is
eligible. **Anomaly detection** (`tools/detect.py`): `detect_anomalies`/`group_incidents` compare
every site/cell/CSR against absolute thresholds and a same-hour-of-day 7-day baseline median; found
and fixed two real false-positive bugs along the way (queue-drops/CRC-errors are never exactly zero
in normal operation, and even baseline-relative they legitimately spike 3-20× under expected event
load with no fault — both now reported at `severity="info"`, never alone sufficient to raise an
incident). A first `detection_report.py` run found **10/12** real-fault incidents (INC-1005 antenna
misalignment and INC-1011 HVAC throttling missed; INC-1010 core AMF overload treated as structurally
out of scope).

**M3-B follow-up ✅ (2026-11-08)** — three targeted fixes against that report, re-checking the
"structurally undetectable"/"signal-coverage gap" calls against real data rather than accepting them:
(1) **market-wide incidents** — INC-1010's RRC-setup-success drop *was* already being caught per-site
(it just produced 5 separate per-ring incidents instead of 1); `group_incidents` now merges every
ring-scoped incident into one `scope="market"` incident when real anomalies span
`MARKET_WIDE_RING_THRESHOLD` (3 of 5) or more rings at once, attaching the active `AMF-POOL1-02`
"Processing overload" CORE alarm as `core_evidence` via a new `alarms.get_core_alarms(as_of)` tool
(CORE alarms have no site/ring, confirmed directly against `fact_alarms`); (2) a generic
`thp_degradation_pct` signal (site `dl_user_thp_mbps` ≥35% below baseline at comparable-or-lower PRB
load) catches INC-1011's throughput-only HVAC symptom; (3) a generic `traffic_drop_with_alarm` signal
(cell volume ≥40% below baseline co-occurring with an active VSWR/HVAC/temperature alarm on the same
site) catches INC-1005's antenna misalignment. All three thresholds are telecom rules-of-thumb in
`constants.py` (`MARKET_WIDE_RING_THRESHOLD`, `THP_DROP_RATIO`, `VOLUME_DROP_RATIO`), not tuned to the
observed incident magnitudes. Re-ran `detection_report.py`: **13/13** real-fault incidents now
detected, both negative controls (INC-1009 expected event load, INC-1017 mains failure/no impact)
still correctly produce no incident. 188 tests green (`just test`: 164 unit, up from 156; `just
test-integration`: 24, all still passing including the pre-existing primary scenario/RS-02/17-Oct scenarios).
M5 (LangGraph agents) is next; M4 (RAG) is queued before it per the milestone order above.

**Known false positive for M10 review:** at 17-Oct 21:00 (the "expected event load, no fault"
scenario), `group_incidents` returns one real `scope="ring"` candidate incident on **R1** (severity
`warning`, `loss_pct` at 0.0778% — just over `DEGRADED_LOSS_FLOOR_PCT`'s 0.05% floor) alongside the
correctly-informational R3/R4 venue rings. R1 isn't part of this scenario's event at all, so this
reads as realistic background transport noise crossing the absolute floor, not a venue-load
artifact — but it *would* surface as a candidate incident on the Overview page. Worth a look during
M10 hardening: either accept it as realistic noise (the floor is already sourced from
`action_catalog.csv`'s own "healthy" definition) or add a minimum-duration/persistence check before
a single-sample loss spike counts as a candidate incident.

**M4 RAG** – vault chunked by heading, embedded, searchable; KI-7712 (KV-001) and KV-004 retrieved for the primary scenario query.

**M4 RAG ✅ (2026-11-09)** — Two companion fixes first: (1) `Settings`' `env_file=".env"` was resolved
relative to CWD, and every `just` recipe `cd`s into `backend/` first, so the repo-root `.env` (and the
Azure OpenAI key) was silently never loaded; now resolved absolutely from `_REPO_ROOT =
Path(__file__).resolve().parents[4]`. (2) `LLMProvider.AZURE_OPENAI` plus `azure_openai_endpoint`/
`azure_openai_api_version`/`azure_openai_chat_deployment`/`azure_openai_embedding_deployment` added to
`Settings`; new `nih.llm.factory.get_chat_model()`/`get_embedder()` are the only place provider
differences live (`AzureChatOpenAI`/`AzureOpenAIEmbeddings` vs `ChatOpenAI`/`OpenAIEmbeddings`) —
built with `check_embedding_ctx_length=False` since LangChain's default length-safety path downloads a
`tiktoken` BPE file from a third-party host on first use, an avoidable runtime dependency this corpus
(every chunk well under any context limit) doesn't need.

Fixing the `.env` bug had two further knock-on effects, both root-caused and fixed centrally rather
than worked around. **(a) Blank placeholder env values:** the repo-root `.env` has `NIH_DATABRICKS_
HOST=`/`NIH_DATABRICKS_HTTP_PATH=` present but empty (not omitted) alongside a real `NIH_DATABRICKS_
TOKEN` — previously invisible since the file never loaded, this broke `DatabricksBackend`'s auth-path
selection once it did (`databricks_token is not None` took the PAT branch, which then required a host
that was an empty string, not absent). Fixed with a new `Settings` `model_validator(mode="before")`
(`_blank_optional_strings_to_none`) that treats a blank/whitespace-only value in any of 13 named
optional fields as unset, before any other validator runs — so `_derive_databricks_http_path` and
`DatabricksBackend`'s OAuth-profile fallback both work exactly as if the lines had been omitted, with
no special-casing anywhere that reads these fields. **(b) tz-aware timestamps:** with the real `.env`
now applied, 4 integration tests broke — `databricks-sql-connector`'s Arrow result format tags every
TIMESTAMP column with a timezone ("Etc/UTC"), which pandas infers as a native tz-aware `datetime64[us,
UTC]` column, and `nih.tools.asof`'s masking functions compare against a naive `datetime`, which pandas
rejects outright (`TypeError`) rather than silently miscomparing. Fixed centrally: a new
`nih.data.base.normalize_timezone_columns` converts any tz-aware column to UTC then drops the tz
(preserving the correct wall-clock digits even if a column were ever tagged with a non-UTC zone, not
merely stripping whatever tag is present), called by both `DatabricksBackend.query()` and
`DuckDBBackend.query()` (parity, even though DuckDB doesn't produce tz-aware columns in practice) —
every `*_local`/`*_utc` column in this dataset is a naive wall-clock value by convention, and no tool
must ever see otherwise.

Core build: `nih.rag.chunker.chunk_markdown_doc` splits each of the 12 vault documents by heading,
table rows one-per-chunk (header repeated) — 48 chunks total. `scripts/build_kb_index.py` (`just
build-kb`) embeds via Azure OpenAI `text-embedding-3-small` (cached by content hash) and writes both
`data/kb/kb_chunks.parquet` and the Delta table `nih_reference.kb_chunks` (the one write the backend
makes, via its own script-local connection, never through `nih.data`). `nih.rag.retriever.retrieve`
hybrid-searches (hand-rolled BM25 + embedding cosine similarity, RRF-fused) in pure Python/numpy over
the parquet, with a BM25-only fallback when no embedder/network is available. A real retrieval-quality
gap was found and fixed along the way: BM25/embeddings were scoring each chunk's bare body text, which
often never repeats its own heading or document title verbatim — "preconditions for traffic steering
to neighbour cells" ranked KV-006 below three unrelated documents, since KV-006's Preconditions
section body is a bullet list that never contains the word "preconditions". `chunk_search_text` (title
+ section_path + body) is now what gets embedded/scored instead, fixing this without any further
retuning (see `docs/adr/0002-rag-design.md`). `nih.tools.asof.kb_doc_visible` adds the vault's one
visibility rule (date-granularity, since `doc_date` has no time-of-day) as a new Layer 3 alongside the
existing SQL-fragment/pandas-masking layers. `nih.tools.knowledge.search_knowledge`/`get_document` wrap
retrieval in the same `Evidence`/`ToolResult` contract as every other tool.

Confirmed against the real, fully-embedded index (48/48 chunks embedded, 0 warnings): primary scenario query
("packet loss and queue drops under heavy load after router upgrade to 7.5.0") at `as_of = 2026-10-30
19:15` → rank 2 `KV-001 :: 5. Known issues > KI-7712`, rank 3 `KV-004 :: Root cause`; the same query at
`as_of = 2026-10-18` returns no `KV-001` chunk at all. Labelled set
(`backend/tests/data/kb_queries.yaml`, `backend/tests/test_rag_retrieval_quality.py`): **hit@1 = 5/6,
hit@3 = 6/6, hit@5 = 6/6**. 235 tests green (`just test`: 210 unit, up from 164; `just test-integration`:
25/25, up from 24, every pre-existing primary scenario/RS-02/17-Oct/query-library scenario still passing alongside
the new retrieval-quality test against real embeddings). M5 (LangGraph agents) is next.

**M5 Agents** – LangGraph graph per docs/02; streamed trace; deterministic action precondition checks;
eval harness scores RS-01..RS-07 (root cause, action, avoided action) and writes a report. Target ≥ 6/7 with the primary scenario correct.

**M5-A ✅ (2026-11-09)** — `nih.agents` (`state`/`tooling`/`trace`/`validators`/`taxonomy`/`graph` +
`nodes/{supervisor,ran_agent,transport_agent,change_agent,power_weather_agent,event_context_agent,
core_agent,knowledge_agent,hypothesis_ranker,action_arbiter,report_writer}`) built and run end to end
against the real DuckDB export and a real Azure OpenAI (`gpt-5-mini`) deployment — the graph diagram
in `docs/02_architecture.md` is the actual compiled `StateGraph`, not a plan. 47 unit tests green
(`just test`: 243 total, up from 210) plus one primary scenario integration test
(`backend/tests/test_primary_scenario_rca_integration.py`, `just test-integration`, real LLM + DuckDB, skips if
either isn't configured).

As_of safety (principle #2) is structural, not just convention: `tooling._strip_as_of` rebuilds every
tool's pydantic args model with `as_of` removed and `extra="forbid"`, so a scripted LLM payload that
still includes `as_of` fails validation before the handler runs; the real value is bound into the
handler closure, with no parameter through which a caller-supplied one could ever reach it (tested
both ways in `test_agents_tooling_asof.py`). Action eligibility (principle #3) stays 100%
deterministic — a real tools-layer gap was found and designed around rather than patched into
`tools/actions.py` (out of scope to modify): `check_action`/`rank_actions` discard the `Evidence`
objects their internal checks compute, keeping only `evidence_id` strings that never resolve against
a run's evidence store, so action-eligibility output is explicitly exempt from the citation validator
(it's code output, not an LLM claim, and its `rule_text`/`observed_value`/`threshold` are already
fully traceable without a citation). `rank_actions` itself documents that it does not pick
"monitor vs. a real fix" by severity — `action_arbiter`'s own judgment call (prefer the lowest-risk
eligible **non-monitor** action, falling back to `ACT-MONITOR-01` only when nothing else is eligible)
is what keeps a risk-tier-0, always-eligible monitor action from silently winning every ranking.

Three real correctness gaps were found and fixed by actually running the primary scenario against a real
LLM, not just unit tests (dense LLM agent systems fail in ways only a real run surfaces): (1) a
specialist's `HumanMessage` originally carried only the free-text question, no structured incident
data — observed inventing a nonexistent `site_id="riverside"` from the question's wording instead of
using the real `MKC021`/`R3` ids from the detected incident; fixed by passing the candidate incident's
ring/sites/`top_symptoms` explicitly. (2) the supervisor's deterministic dispatch correction only
force-included the taxonomy-mapped agent for the LLM's own (sometimes wrong) classification guess —
observed a plausible-but-wrong "expected event load" guess silently starving `transport_agent`/
`change_agent` of a dispatch even though the detected anomaly signals (`loss_pct`) are transport-domain
by construction; fixed with `_SIGNAL_TO_AGENTS`, a deterministic raw-signal-to-agent map applied
regardless of the LLM's L3 guess. (3) `_tool_message_summary` only surfaced each evidence item's
aggregate `title`/`summary` (e.g. "16 changes"), never individual `rows` — a specialist literally could
not name a specific suspect change/build from an aggregate count; fixed by rendering a capped sample of
each evidence's rows into the tool-call transcript. `action_arbiter` was also hardened against an
uncaught `ValueError` when a hypothesis' candidate actions need cell/link-grain targets the generic
ring/site-based target resolution didn't supply (`_resolve_cells_for_sites` added; the whole
assessment step wrapped in try/except, degrading to "no action assessed" rather than crashing).

Confirmed against a real, saved primary scenario run (`just rca --question "Riverside cluster is degrading during
the concert. What is the root cause and what should we do?" --as-of "2026-10-30 19:15"`,
`backend/data/runs/20261109T105106.json`): root cause **Transport / Router software / Software defect -
QoS/queuing** (confidence 0.88), evidence citing `compare_rings` (R3 mean loss 2.93% at ≥91.2% util vs
R4 0.01% at ≥85.4% — the control-group argument), `CHG-1027-014`/7.5.0 rollout + 14-CSR footprint
(`get_sw_footprint`), and `KV-001`/KI-7712 + `KV-003`/`KV-004` (`search_knowledge`/`get_document`);
recommended `ACT-CSR-QOS-01` with "Transport engineer sign-off + emergency CAB" approval;
`ACT-STEER-01` rejected on all four preconditions (PRB 90.2% ≥ 70%, backhaul 99.7% ≥ 60%, 5 open
alarms, blast radius 12 > 6); "Unplanned congestion" and "Radio unit failure" both dismissed as red
herrings with reasons citing the same control-group/software-build evidence. **Flagged, not yet
fixed:** the hypothesis ranker's exact L2/L3 call is LLM-dependent and was observed to vary run-to-run
(e.g. "Degraded optic / CRC errors" or "Leased circuit" on two other runs, both plausible given the
same alarm evidence but missing the control-group/change correlation) — iterative prompt tuning
against the full RS-01..RS-07 set is explicitly M5-B/eval-harness work, not M5-A's.

**M6 API + M7 Portal ✅ (2026-11-09)** — FastAPI backend and Next.js portal built together, each
new endpoint consumed by a real page before moving on.

**Backend** (`backend/src/nih/api/`): seven routers (`clock`, `overview`, `incidents`, `rca`,
`ask`, `kb`, `powerbi`) mounted on the existing `/health` app, CORS scoped to
`localhost:3000`. Two small new `nih.tools` modules back the REST endpoints, reusing M3-M5
unchanged: `tools/overview.py` (KPI cards/trend/site-map points, traffic-weighted — never
averaged — percentages, over `mart_network_health_15m`, gap-row-safe) and `tools/ask.py` (one
structured-output LLM call picks a Q01-Q20 template id + params, which `run_query_template`
still fully validates — CLAUDE.md's "text-to-SQL limited to approved templates" rule holds
end to end). `POST /api/rca/stream` runs `build_graph().stream(..., stream_mode=["custom",
"values"])` directly (not `nih.agents.graph`'s two separate stream/invoke entrypoints, which
would re-run the graph twice) on a worker thread, relayed to the SSE generator through a plain
`queue.Queue` polled via `asyncio.to_thread`; the `event: report` payload carries the full
`state.evidence` store alongside the thin `RCAReport`, since the UI's evidence cards need the
real rows/columns/source-tables `RCAReport.evidence_table` doesn't carry. `GET
/api/rca/cached/{name}` replays a saved `data/runs/*.json` run's real trace with its gaps
clamped to `[0.15s, 1.5s]` (`CACHED_REPLAY_MIN/MAX_GAP_SECONDS`) — demo-safe, no LLM call.
`POST /api/rca/save` persists the last completed `/stream` run from a process-wide, single-slot
`_last_completed_run` (mirrors `scripts/run_rca.py`'s own no-multi-tenancy simplicity). New
`NIH_POWERBI_EMBED_URL` setting (plumbed through, M8 fills in a real report). 28 new backend
tests (API routes with a fake graph/chat model + DuckDB fixtures, plus two `tools/overview.py`
unit-test files) — 322 unit tests green (`just test`), `ruff`/`mypy --strict` clean (added one
`ruff` config line: FastAPI's `Depends(...)`-as-default idiom needed
`flake8-bugbear.extend-immutable-calls`).

**Frontend** (`frontend/src/`): sidebar shell (Monitoring: Overview, BI Dashboards;
Intelligence: Root Cause AI, Ask the Network, Knowledge Base) + top-bar replay-clock picker
(demo-moment presets from `GET /api/clock`, hand-curated in `nih.replay.clock` — never the eval
answer key) + light/dark toggle, all via a typed `src/lib/api.ts`/`types.ts` client and one
data-fetching hook per resource (`src/hooks/`, components stay presentational). **Overview**:
4 KPI cards, an ECharts drop%/loss% trend, a react-leaflet/OSM site map (plain SVG scatter
fallback when `navigator.onLine` is false), and an incidents table whose "Investigate" button
opens Root Cause AI pre-filled via query params. **Root Cause AI**: question box + Run / "Play
saved run", a live SSE agent timeline (grouped by node, spinner while running) built on a
hand-rolled SSE reader (`src/lib/sse.ts` — the browser's `EventSource` can't do the `POST` body
`/stream` needs), and the final report panel (root cause + confidence badge, discriminator
scorecard, evidence cards, dismissed red herrings, recommended action with local-only
Approve/Reject, rejected actions in red, markdown export). **Ask the Network**: chat-style,
table + one-line summary + template id used. **Knowledge Base**: search -> click a hit to view
the full document. **BI Dashboards**: iframes `GET /api/powerbi/config`'s `embed_url`, or a
friendly setup note until M8. `npm run lint` (eslint, including the newer
`react-hooks/set-state-in-effect` rule — 4 legitimate browser-only-state-on-mount cases
annotated, not disabled wholesale) and `npm run build` (tsc via Next 16's Turbopack build) both
clean; smoke-tested by running `just run-api` + `just run-web` together and loading all 5 routes.

**Known gaps for later milestones:** Power BI embed is plumbed but unconfigured (M8); the
Approve/Reject action buttons are local UI state only, no backend write-back (matches the task
brief's scope); the site map's fallback is a judgment call (plain SVG scatter, not a second
tile provider).

**M8 Power BI** – PBIP semantic model (DirectQuery to gold), 3–5 report pages, embedded via MSAL + powerbi-client-react,
auto page refresh, replay streamer advancing the network clock.

**M8 ✅ (2026-11-09, scoped down)** — Delivered as **manual Power BI via the secure-embed URL** in
`NIH_POWERBI_EMBED_URL` (presenter signs in to Power BI directly; the portal iframes the "embed for
your organization" URL via `GET /api/powerbi/config`, falling back to a friendly setup note when
unset). This is explicitly narrower than the acceptance criteria above — no PBIP semantic model, no
3–5 built report pages, no MSAL/`powerbi-client-react` token-minting flow, no auto page refresh or
replay streamer. Acceptable for a presenter-only, LatentView-signs-in demo (per
`.claude/skills/verizon-rca-project-context/`'s "only LatentView presents, no external users" scope
decision); a real embedded semantic model remains future work if Power BI needs to be interactive
for end users.

**M9** – Ask the Network chat (template-bound SQL with chart/table answers), Knowledge Base search, UI polish.

**M9 ✅ (ASK2)** — Ask the Network was rebuilt as a real multi-step, tool-calling agent
(`nih.agents.ask_agent`, `POST /api/ask/stream`, SSE) reusing the same `as_of`-safe,
budget-capped tool-binding layer (`nih.agents.tooling.bind_tools_for`) as the 7 RCA specialists,
replacing the earlier one-shot `/api/ask` template picker described under M6/M7 below (which could
only ever pick exactly one Q01–Q20 template and had no multi-step reasoning). The portal chat now
shows live tool-call chips while the agent is "thinking", a short cited answer, up to 2 result
tables, and 3 clickable follow-up questions, with conversation memory (last ~6 turns) for
follow-ups like "and for R4?". Knowledge Base page/search and general UI polish were already
delivered under M6/M7 below.

**M9 polish pass (2026-11-09)** — Fixed a `detect_anomalies` crash on NaN entity ids (NULL-joined
rows / market-wide signals): added a shared `nan_to_none`/`opt_str`/`opt_float` helper
(`nih.tools.evidence`), made `Anomaly.entity_id` optional, and made ask_agent degrade a tool's
`ValidationError` to a short, non-technical note instead of ever feeding a raw pydantic trace
toward the final answer. Added `list_incident_history(start, end)` (`nih.tools.impact`) and
`list_documents` (`nih.tools.knowledge`, registered for ask_agent) for "what incidents happened in
this window" and knowledge-base browse/count questions. Ask the Network now uses the full content
width (no more clipped-left-edge chat bubbles); Knowledge Base got a "how search works" header
card, 6 sample-question chips, a responsive square-card results/browse grid with highlighted
matches, and a side panel for the opened document.

**M10** – dry-run script, cached primary scenario run, offline DuckDB mode, demo runbook, README, screenshots/video fallback.

**M10 ✅ (ASK2)** — `docs/demo_runbook.md` is the demo-script deliverable (pre-demo checklist +
click-by-click script + backup/fallback notes + timing guide). "Cached runs" = the 3 canonical
saved runs (`concert-night`, `steering-decision`, `early-warning`) produced by the new
`just save-demo-runs` recipe (calls `scripts/run_rca.py --save-as <slug>` directly, no running API
needed) and shown under friendly names (not raw timestamp filenames) in the Root Cause AI "Play a
saved run" dropdown. "Offline mode" = `NIH_DATA_BACKEND=duckdb` (pre-existing) plus a new
`GET /health` `llm_reachable` field and an honest "Offline – replay mode" badge in the portal header
that shows whenever the backend or the configured LLM is unreachable, so the presenter always knows
whether saved-run replay is the safer path. README's Quick Start was expanded to include
`export-parquet`/`build-kb`/`save-demo-runs`. **Not completed by code alone** — "end-to-end dry run"
and "screenshots/video fallback" are manual, presenter-side actions this milestone's tooling
enables but does not itself perform; run through `docs/demo_runbook.md` once before the real demo.
