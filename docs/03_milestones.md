# 03 · Milestones

Rule: one milestone at a time. Each ends with tests and a checkpoint, then **stop for Bharath's go-ahead**.
Claude Code updates the Status column when a milestone completes.

| # | Milestone | PACE | Status |
|---|---|---|---|
| M0 | Context pack: CLAUDE.md, skills, docs, .gitignore | Plan | ✅ Done |
| M1 | Repo foundation: structure, tooling, config, git init | Construct (setup) | ✅ Done |
| M2 | Databricks data foundation: bronze → silver → gold + data-quality report | Analyze | ✅ Done |
| M3 | Data access layer + as_of-safe agent tools (Databricks + DuckDB fallback) | Construct | ⏳ Next |
| M4 | Knowledge vault RAG | Construct | ☐ |
| M5 | LangGraph multi-agent RCA + eval harness (RS-01..RS-07) | Construct | ☐ |
| M6 | FastAPI backend: REST + SSE agent stream + replay clock + Power BI config | Construct | ☐ |
| M7 | Portal shell + Overview + Root Cause AI pages | Construct | ☐ |
| M8 | Power BI: semantic model, report pages, embed in portal, replay streamer | Construct | ☐ |
| M9 | Ask the Network + Knowledge Base pages, polish | Construct | ☐ |
| M10 | Demo hardening: end-to-end dry run, cached runs, offline mode, demo script | Execute | ☐ |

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
- Data-quality and EDA notebook: row counts vs README, gaps found, hero-incident sanity charts (R3 vs R4 loss vs utilisation).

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
104.36% — gap-null invariant). Hero sanity confirmed: `fn_csr_sw_asof('2026-10-30 19:15:00')`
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
- Unit tests prove no post-as_of leakage and that the hero evidence is retrievable at 30 Oct 19:15.

**M4 RAG** – vault chunked by heading, embedded, searchable; KI-7712 (KV-001) and KV-004 retrieved for the hero query.

**M5 Agents** – LangGraph graph per docs/02; streamed trace; deterministic action precondition checks;
eval harness scores RS-01..RS-07 (root cause, action, avoided action) and writes a report. Target ≥ 6/7 with the hero correct.

**M6 API** – endpoints per docs/02, SSE streaming, cached runs, OpenAPI docs, tests.

**M7 Portal** – sidebar layout per the reference template, Overview (KPI cards, trends, map, incidents) and the
Root Cause AI page (live trace, evidence cards, ranked hypotheses, topology propagation, approve/reject).

**M8 Power BI** – PBIP semantic model (DirectQuery to gold), 3–5 report pages, embedded via MSAL + powerbi-client-react,
auto page refresh, replay streamer advancing the network clock.

**M9** – Ask the Network chat (template-bound SQL with chart/table answers), Knowledge Base search, UI polish.

**M10** – dry-run script, cached hero run, offline DuckDB mode, demo runbook, README, screenshots/video fallback.
