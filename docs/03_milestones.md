# 03 · Milestones

Rule: one milestone at a time. Each ends with tests and a checkpoint, then **stop for Bharath's go-ahead**.
Claude Code updates the Status column when a milestone completes.

| # | Milestone | PACE | Status |
|---|---|---|---|
| M0 | Context pack: CLAUDE.md, skills, docs, .gitignore | Plan | ✅ Done |
| M1 | Repo foundation: structure, tooling, config, git init | Construct (setup) | ✅ Done |
| M2 | Databricks data foundation: bronze → silver → gold + data-quality report | Analyze | ⏳ Next |
| M3 | Data access layer + as_of-safe agent tools (Databricks + DuckDB fallback) | Construct | ☐ |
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
