# backend/

FastAPI + LangGraph backend for the Network Intelligence Hub. Python package `nih` under
`src/nih/`, managed with `uv`.

## What will live here

- `src/nih/config/` — settings (pydantic-settings) and logging setup.
- `src/nih/data/` — Databricks / DuckDB data access layer.
- `src/nih/tools/` — `as_of`-safe, read-only agent tools (evidence retrieval).
- `src/nih/agents/` — LangGraph multi-agent RCA graph (supervisor, domain agents, arbiter).
- `src/nih/rag/` — knowledge-vault retrieval over the Databricks Vector Search / local Chroma.
- `src/nih/api/` — FastAPI app: REST + SSE endpoints consumed by the frontend and Power BI.
- `src/nih/replay/` — replay clock (`as_of` management) for demo-safe time travel.
- `tests/` — pytest suite, one test file per module.

See `docs/02_architecture.md` for the full component design and `.claude/skills/
coding-standards/SKILL.md` for the coding conventions used throughout this package.

## Filled in by

**M1** (this milestone — project scaffolding, config, health check only). Business logic
arrives in **M2–M6**.

## Local development

```bash
cd backend
uv sync              # install dependencies into backend/.venv
uv run ruff check .  # lint
uv run mypy src      # type-check
uv run pytest        # run tests
uv run uvicorn nih.api.main:app --reload   # start the API (GET /health)
```
