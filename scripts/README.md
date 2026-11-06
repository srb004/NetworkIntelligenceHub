# scripts/

One-off operational helpers that don't belong inside the `backend` package: data upload,
environment seeding, and demo-run scripts.

## What will live here

- Upload scripts that push the `qih_telecom_synthetic_v1/` reference CSVs into Databricks
  bronze tables (read-only source, never modified in place).
- Seed / reset scripts for the DuckDB offline fallback.
- "Run the demo" helper scripts (start backend, start frontend, warm cached agent runs).

## Filled in by

**M2** (Databricks data foundation) onward, as each milestone needs its own operational
tooling.
