# 02 · Architecture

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

## Components
| Component | Tech | Notes |
|---|---|---|
| Data platform | Databricks UC, SQL warehouse | Main source. Catalog name from env `DATABRICKS_CATALOG`. |
| Offline fallback | DuckDB over the same silver/gold logic | Same tool interface, switched by `NIH_DATA_BACKEND=databricks\|duckdb`. |
| Agents | LangGraph + LangChain, OpenAI | Model name from env; provider-agnostic wrapper. |
| RAG | Chunked Markdown vault; embeddings (OpenAI); Databricks Vector Search or local Chroma | Cite doc_id + section. |
| API | FastAPI, pydantic v2, SSE | `/incidents`, `/rca/run` (stream), `/ask`, `/kb/search`, `/overview`, `/replay/clock`, `/powerbi/config`. |
| Frontend | Next.js App Router, TS strict, Tailwind, shadcn/ui, ECharts, React Flow, map | Layout follows the reference admin template: left sidebar, KPI cards, charts, tables. |
| BI | Power BI PPU, DirectQuery to Databricks, auto page refresh | Embed for your organization; presenter signs in (MSAL); token type Aad. |

## Agent design (LangGraph)
- **Supervisor / triage**: reads the question, incident and as_of; classifies with `reference/taxonomy.csv`; dispatches agents.
- **Domain agents** (from the taxonomy `routed_to_agent` column): `ran_agent`, `transport_agent`, `change_agent`,
  `power_weather_agent`, `event_context_agent`, `core_agent`.
- **knowledge_agent**: RAG over the vault (release notes, MOPs, post-mortems).
- **hypothesis_ranker**: merges evidence, scores hypotheses, explicitly tests red herrings / look-alikes.
- **action_arbiter**: maps the root cause to `action_catalog`, checks preconditions **deterministically**
  (e.g. steering needs target backhaul < 60%, no transport alarms), and outputs the action plus approval required.
- **report_writer**: produces the RCA report (summary, timeline, evidence with citations, impact, action).
- Shared state: incident, as_of, evidence[], hypotheses[], trace[]. Every step is streamed to the UI.

## Key cross-cutting rules
`as_of` filtering in every tool · UTC vs local normalisation · read-only SQL · eval schema isolated ·
cached runs for demo · provider-swappable LLM.
