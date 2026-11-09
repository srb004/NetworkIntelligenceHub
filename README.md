# Network Intelligence Hub

AI multi-agent **Root Cause Analysis (RCA)** for network outages, with embedded Power BI
monitoring on Databricks data — a production-grade demo portal built with Bharath (LatentView)
for Verizon.

See `docs/01_plan.md` for the full problem statement, scope, and success metrics.

## Architecture

```
 qih_telecom_synthetic_v1 (CSV, read-only reference)
        │  scripts/upload → Databricks Volume
        ▼
 ┌──────────────────────── Databricks (Unity Catalog) ────────────────────────┐
 │ nih_bronze  → raw CSV as tables (18) + reference (5)                        │
 │ nih_silver  → typed, UTC-normalised, deduped, gap-flagged                   │
 │ nih_gold    → analysis-ready views: site/ring health, CSR software as-of,   │
 │               incident timelines, KPI marts for Power BI                    │
 │ nih_eval    → answer key (agents have NO grant)                             │
 │ SQL warehouse  ·  (optional) Vector Search index for knowledge vault        │
 └──────────────┬──────────────────────────────────────┬──────────────────────┘
                │ DirectQuery                           │ databricks-sql-connector
                ▼                                       ▼
   Power BI semantic model + reports          FastAPI backend (Python package `nih`)
   (PPU workspace, auto page refresh)          ├─ tools/   as_of-safe evidence functions
                │                               ├─ rag/     knowledge vault retrieval
                │ powerbi-client-react          ├─ agents/  LangGraph supervisor + domain agents
                │ (Aad token via MSAL)          ├─ api/     REST + SSE (agent trace stream)
                ▼                               └─ replay/  simulated network clock / streamer
   ┌──────────────── Next.js portal "Network Intelligence Hub" ────────────────┐
   │ Overview · BI Dashboards · Root Cause AI · Ask the Network · Knowledge ·  │
   │ Replay/Settings                                                           │
   └───────────────────────────────────────────────────────────────────────────┘
```

Full component design: `docs/02_architecture.md`. Stack rationale and the Power BI embedding
decision: `docs/adr/0001-stack-choice.md`.

## Repository layout

```
Verizon_POC/
├── CLAUDE.md                  # Claude Code project instructions
├── .claude/                   # Claude Code settings + project skills
├── docs/                      # plan, architecture, milestones, storyline, data plan, ADRs
├── qih_telecom_synthetic_v1/  # READ-ONLY reference pack (gitignored, never committed)
├── databricks/                # notebooks / SQL / jobs: bronze → silver → gold, vector index
├── backend/                   # FastAPI + LangGraph agents (Python package: nih)
├── frontend/                  # Next.js + TypeScript + Tailwind + shadcn/ui portal
├── powerbi/                   # PBIP project, DAX notes, embed setup guide
├── scripts/                   # one-off helpers (upload, seed, run demo)
└── tests/eval/                # RCA evaluation harness (RS-01..RS-07)
```

Each top-level folder has its own `README.md` describing what will land there and in which
milestone.

## Quick start

Prerequisites: Python 3.11+, [`uv`](https://docs.astral.sh/uv/), Node.js 20+,
[`just`](https://github.com/casey/just) (this repo uses a `justfile` instead of a `Makefile` —
`make` isn't available on the primary dev machine).

```bash
just setup           # install backend + frontend dependencies
just lint            # ruff (backend) + eslint (frontend)
just typecheck       # mypy (backend) + tsc (frontend)
just test            # backend pytest suite
just export-parquet  # refresh the DuckDB offline fallback from Databricks (needs CD_Cluster OAuth)
just build-kb        # refresh the knowledge-vault RAG index
just save-demo-runs  # regenerate the 3 canonical saved demo runs (see docs/demo_runbook.md)
just run-api         # FastAPI dev server -> GET http://127.0.0.1:8000/health
just run-web         # Next.js dev server -> http://localhost:3000
```

Copy `.env.example` to `.env` and fill in real values before connecting to Databricks, an LLM
provider, or Power BI. Never commit `.env`. Set `NIH_POWERBI_EMBED_URL` to the PPU secure-embed
URL to see real BI Dashboards content; leave it unset to see a friendly setup-note fallback
instead.

For a live demo, see `docs/demo_runbook.md` for the full pre-demo checklist and click-by-click
script.

## Project status

Work proceeds one milestone at a time, each ending with a checkpoint for Bharath's go-ahead —
see the full milestone table and acceptance criteria in `docs/03_milestones.md`.
