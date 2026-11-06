# ADR 0001: Stack choice and Power BI embedding model

- **Status:** Accepted
- **Date:** 2026-11-06
- **Milestone:** M1 — Repo foundation

## Context

The Network Intelligence Hub needs a backend that can run a LangGraph multi-agent RCA
pipeline against Databricks data, a frontend portal that embeds live Power BI dashboards, and
a data platform that supports both a Databricks-backed demo environment and an offline
fallback for rehearsal without connectivity. See `docs/01_plan.md` and
`docs/02_architecture.md` for the full problem statement and component design.

## Decision

**Backend:** Python 3.11+, managed with `uv`, package `nih`. FastAPI for the HTTP/SSE surface,
LangChain + LangGraph for the multi-agent graph, `databricks-sql-connector` for Unity Catalog
access with DuckDB as an offline fallback (`NIH_DATA_BACKEND=databricks|duckdb`), pydantic v2 /
pydantic-settings for all data contracts and configuration. Lint/format with `ruff`, type-check
with `mypy`, test with `pytest`.

**Frontend:** Next.js (App Router) + TypeScript (strict) + Tailwind + shadcn/ui, ECharts for
custom charts, React Flow for the agent evidence graph, `powerbi-client-react` for embedded BI,
MSAL for Entra ID auth.

**Data platform:** Databricks Unity Catalog as the primary source (`nih_bronze` → `nih_silver`
→ `nih_gold`, plus an isolated `nih_eval` answer-key schema that only the eval harness reads),
with DuckDB as a local fallback so the demo can run without Databricks connectivity.

**Power BI embedding:** Premium Per User (PPU), using the **"embed for your organization"**
pattern — each viewer signs in with their own Entra ID identity and the report runs under
their own Power BI license, rather than a single service-principal "embed for your customers"
setup. This matches the demo's internal-audience scope (no external user login, per
`docs/01_plan.md`'s stated out-of-scope list) and avoids provisioning a Power BI
capacity/service-principal purely for a demo.

**Tooling fallback:** `make` is not available on this Windows dev machine, so the repo uses a
`justfile` (run via `just`) instead of a `Makefile`, per CLAUDE.md's own stated fallback rule.

## Consequences

- The backend's LLM provider is kept swappable (`NIH_LLM_PROVIDER`) so the demo isn't locked to
  a single vendor.
- Every agent tool and Power BI DirectQuery visual must respect the same `as_of` replay clock
  (see `nih.replay`), since PPU embedding runs live queries against the gold layer rather than
  pre-baked exports.
- Running the portal requires each demo viewer to have a Power BI Pro/PPU-eligible Entra ID
  account; this is acceptable for an internal LatentView/Verizon demo audience.
