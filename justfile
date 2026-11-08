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

# Lint backend + scripts/ (ruff, backend's config applied explicitly since
# scripts/ sits outside backend/) and frontend (eslint).
lint:
    cd backend && uv run ruff check --config pyproject.toml . ../scripts
    cd frontend && npm run lint

# Auto-format backend code + scripts/ (ruff format).
format:
    cd backend && uv run ruff format --config pyproject.toml . ../scripts

# Type-check backend + scripts/ (mypy) and frontend (tsc via next build).
typecheck:
    cd backend && uv run mypy --config-file pyproject.toml src ../scripts
    cd frontend && npx tsc --noEmit

# Run backend unit tests (DuckDB + fixtures; excludes @pytest.mark.integration).
test:
    cd backend && uv run pytest -m "not integration"

# Run backend integration tests (real Databricks via the CD_Cluster profile,
# plus the DuckDB/Databricks parity check -- requires `just export-parquet`
# to have been run first).
test-integration:
    cd backend && uv run pytest -m integration

# Export every nih_gold/nih_silver/nih_reference table used by nih.tools to
# local parquet (data/parquet/, gitignored) for the DuckDB offline backend.
# Requires the CD_Cluster OAuth profile to already be logged in.
export-parquet:
    cd backend && uv run python ../scripts/export_gold_parquet.py

# Start the FastAPI backend with auto-reload.
run-api:
    cd backend && uv run uvicorn nih.api.main:app --reload

# Start the Next.js dev server.
run-web:
    cd frontend && npm run dev

# Copy the read-only reference pack's raw files into the Databricks volumes
# staged by databricks/notebooks/00_setup_schemas_volumes.py. Never modifies
# qih_telecom_synthetic_v1/ -- copy only. See scripts/upload_raw.md.
upload-raw catalog="dbx_migration_poc":
    databricks fs cp -r qih_telecom_synthetic_v1/bronze dbfs:/Volumes/{{catalog}}/nih_bronze/raw_files/bronze --overwrite -p CD_Cluster
    databricks fs cp -r qih_telecom_synthetic_v1/reference dbfs:/Volumes/{{catalog}}/nih_bronze/raw_files/reference --overwrite -p CD_Cluster
    databricks fs cp -r qih_telecom_synthetic_v1/knowledge_vault dbfs:/Volumes/{{catalog}}/nih_reference/kb_docs --overwrite -p CD_Cluster
    databricks fs cp qih_telecom_synthetic_v1/knowledge_vault/_doc_index.csv dbfs:/Volumes/{{catalog}}/nih_reference/kb_docs/doc_index.csv --overwrite -p CD_Cluster
    databricks fs cp -r qih_telecom_synthetic_v1/eval dbfs:/Volumes/{{catalog}}/nih_eval/answer_key --overwrite -p CD_Cluster
