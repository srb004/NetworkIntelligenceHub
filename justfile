# justfile — Network Intelligence Hub task runner.
#
# `make` is unavailable on this Windows dev machine, so per CLAUDE.md's own
# fallback rule this project uses `just` instead. Install it with:
#   python -m pip install --user rust-just
# then run recipes as `just <recipe>` from the repo root.

# On Windows, run recipes with cmd.exe instead of `sh` (which Windows lacks
# unless Git Bash is on PATH). Each recipe line runs in its own shell, so
# `cd backend && ...` is scoped to that line only.
set windows-shell := ["cmd.exe", "/c"]

# Install backend + frontend dependencies.
setup:
    cd backend && uv sync
    cd frontend && npm install

# Lint backend (ruff) and frontend (eslint).
lint:
    cd backend && uv run ruff check .
    cd frontend && npm run lint

# Auto-format backend code (ruff format).
format:
    cd backend && uv run ruff format .

# Type-check backend (mypy) and frontend (tsc via next build).
typecheck:
    cd backend && uv run mypy src
    cd frontend && npx tsc --noEmit

# Run backend tests.
test:
    cd backend && uv run pytest

# Start the FastAPI backend with auto-reload.
run-api:
    cd backend && uv run uvicorn nih.api.main:app --reload

# Start the Next.js dev server.
run-web:
    cd frontend && npm run dev
