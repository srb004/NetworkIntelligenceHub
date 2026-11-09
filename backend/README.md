# backend/

FastAPI + LangGraph backend for the Network Intelligence Hub. Python package `nih` under
`src/nih/`, managed with `uv`.

## What lives here

- `src/nih/config/` — settings (pydantic-settings), logging setup, and domain constants.
- `src/nih/data/` — Databricks / DuckDB data access layer (`base`/`databricks`/`duckdb_backend`/
  `factory`/`tables`/`dialect`/`cache`/`errors`). Read-only, `nih_eval`-blind, backend-swappable.
- `src/nih/tools/` — `as_of`-safe, read-only agent tools (evidence retrieval): `evidence`/`asof`
  (the shared leakage-safety contract/rules) plus seven domain modules (`network`/`transport`/
  `alarms`/`changes`/`topology`/`context`/`impact`) and `registry` (M5 tool-calling binding). See
  `docs/tools_catalog.md` for the full per-tool reference.
- `src/nih/agents/` — LangGraph multi-agent RCA graph: `state`/`tooling`/`trace`/`validators`/
  `taxonomy`/`graph` plus one node per agent under `nodes/` (supervisor, seven domain/knowledge
  specialists, hypothesis ranker, deterministic action arbiter, report writer). Public API:
  `run_investigation`/`stream_investigation` (`graph.py`). **M5-A.**
- `src/nih/rag/` — knowledge-vault retrieval over the Databricks Vector Search / local Chroma. **M4.**
- `src/nih/api/` — FastAPI app: REST + SSE endpoints consumed by the frontend and Power BI. **M6.**
- `src/nih/replay/` — replay clock (`as_of` management) for demo-safe time travel. **M6.**
- `tests/` — pytest suite, one test file per module; `@pytest.mark.integration` tests hit real
  Databricks and are excluded from the default run (`just test` vs `just test-integration`).

See `docs/02_architecture.md` for the full component design and `.claude/skills/
coding-standards/SKILL.md` for the coding conventions used throughout this package.

## Filled in by

**M1** (project scaffolding, config, health check). **M3-A/M3-B** (`nih.data` + `nih.tools`: evidence
tools, query library, action-precondition checker, anomaly detection). **M4** (`nih.rag` knowledge
vault retrieval). **M5-A** (`nih.agents` LangGraph multi-agent RCA graph). Remaining business logic
(REST/SSE API, replay clock) arrives in **M6**.

## Run an RCA investigation

```bash
just rca --question "Riverside cluster is degrading during the concert. What is the root cause and what should we do?" --as-of "2026-10-30 19:15"
```

Prints the live agent trace (one line per node/tool-call event as the graph executes), then the
generated markdown report, and saves the full result as JSON to `backend/data/runs/<timestamp>.json`
(gitignored). Needs an LLM API key configured (`NIH_LLM_API_KEY` / `.env`) and either the DuckDB
offline export (`just export-parquet`) or `NIH_DATA_BACKEND=databricks` with the `CD_Cluster` OAuth
profile logged in. Never reads `qih_telecom_synthetic_v1/eval/`.

## Local development

```bash
cd backend
uv sync                      # install dependencies into backend/.venv
uv run ruff check .          # lint (or: just lint, from the repo root, which also covers scripts/)
uv run mypy src              # type-check (or: just typecheck)
uv run pytest -m "not integration"   # unit tests (or: just test)
uv run pytest -m integration        # integration tests: needs the CD_Cluster OAuth profile
                                     # logged in, and `just export-parquet` for the parity test
uv run uvicorn nih.api.main:app --reload   # start the API (GET /health)
```
