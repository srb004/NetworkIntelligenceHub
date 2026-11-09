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

# Lint backend + scripts/ + tests/eval/ (ruff, backend's config applied
# explicitly since they sit outside backend/) and frontend (eslint).
lint:
    cd backend && uv run ruff check --config pyproject.toml . ../scripts ../tests
    cd frontend && npm run lint

# Auto-format backend code + scripts/ + tests/eval/ (ruff format).
format:
    cd backend && uv run ruff format --config pyproject.toml . ../scripts ../tests

# Type-check backend + scripts/ + tests/eval/ (mypy) and frontend (tsc via next build).
typecheck:
    cd backend && uv run mypy --config-file pyproject.toml src ../scripts ../tests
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

# Build/refresh the knowledge-vault RAG index: chunk + embed the read-only
# reference pack's knowledge_vault/, writing data/kb/kb_chunks.parquet
# (gitignored) and the nih_reference.kb_chunks Delta table. Needs an Azure
# OpenAI key (NIH_LLM_API_KEY) for real embeddings -- falls back to a
# BM25-only index with a warning if one isn't configured -- and the
# CD_Cluster OAuth profile for the Delta write.
build-kb:
    cd backend && uv run python ../scripts/build_kb_index.py

# Score nih.tools.detect's anomaly/incident detection recall against the
# ground-truth answer key (the only code path allowed to read
# qih_telecom_synthetic_v1/eval/ -- see tests/eval/detection_report.py).
detection-report:
    cd backend && uv run python ../tests/eval/detection_report.py

# Run one RCA investigation: `just rca "your question" "2026-10-30 19:15"`.
# Named parameters (not *args) so a multi-word question stays ONE argument:
# just re-splits *args on spaces, which broke quoted questions on Windows cmd.
# Prints the live agent trace, then the markdown report, and saves the full
# result JSON to backend/data/runs/<timestamp>.json (gitignored). Never reads
# qih_telecom_synthetic_v1/eval/.
rca question as_of="2026-10-30 19:15":
    cd backend && uv run python ../scripts/run_rca.py --question "{{question}}" --as-of "{{as_of}}"

# Regenerate the 3 canonical saved demo runs (concert-night, steering-decision,
# early-warning) by calling scripts/run_rca.py directly -- no running API
# needed. Overwrites any existing files of the same name under
# backend/data/runs/. Run before a live demo (see docs/demo_runbook.md).
# Note: the "early-warning" save name intentionally does not match the
# replay clock's "early-signal" preset key (backend/src/nih/replay/clock.py)
# -- "early-warning" is the demo-facing name only, left that way so the
# existing, working clock preset is never touched.
save-demo-runs:
    cd backend && uv run python ../scripts/run_rca.py --question "Riverside cluster is degrading during the concert. What is the root cause and what should we do?" --as-of "2026-10-30 19:15" --save-as "concert-night"
    cd backend && uv run python ../scripts/run_rca.py --question "Should we apply traffic steering from the most degraded Riverside site?" --as-of "2026-10-30 21:15" --save-as "steering-decision"
    cd backend && uv run python ../scripts/run_rca.py --question "Care reports buffering near Riverside East. Anything real?" --as-of "2026-10-28 21:30" --save-as "early-warning"

# Score the RCA agent graph against RS-01..RS-07: `just eval --runs 3
# --scenarios RS-01,RS-02`. Requires NIH_DATA_BACKEND=duckdb and a prior
# `just export-parquet`. Writes docs/eval/eval_report_<date>.md (committed)
# and raw per-run JSON to backend/data/eval/ (gitignored). The only other
# code path (besides tests/eval/detection_report.py) allowed to read
# qih_telecom_synthetic_v1/eval/.
eval *args:
    cd backend && uv run python ../tests/eval/run_eval.py {{args}}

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
