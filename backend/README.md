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
- `src/nih/agents/` — LangGraph multi-agent RCA graph (supervisor, domain agents, arbiter). **M5.**
- `src/nih/rag/` — knowledge-vault retrieval over the Databricks Vector Search / local Chroma. **M4.**
- `src/nih/api/` — FastAPI app: REST + SSE endpoints consumed by the frontend and Power BI. **M6.**
- `src/nih/replay/` — replay clock (`as_of` management) for demo-safe time travel. **M6.**
- `tests/` — pytest suite, one test file per module; `@pytest.mark.integration` tests hit real
  Databricks and are excluded from the default run (`just test` vs `just test-integration`).

See `docs/02_architecture.md` for the full component design and `.claude/skills/
coding-standards/SKILL.md` for the coding conventions used throughout this package.

## Filled in by

**M1** (project scaffolding, config, health check). **M3-A** (`nih.data` + `nih.tools`, this
milestone). Remaining business logic arrives in **M4–M6**.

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
