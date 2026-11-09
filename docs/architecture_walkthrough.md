# Network Intelligence Hub: architecture and technical walkthrough

Use this file for two jobs:
1. **Build the architecture diagram** (in PowerPoint, draw.io or Visio). Part A lists every box, every arrow, the groupings and the colours.
2. **Run the technical client walkthrough.** Parts B–E are Mermaid flowcharts and sequence diagrams that VS Code and GitHub render directly. Each comes with talking points.

All diagrams describe the code as committed (backend `nih` package, Next.js `frontend/`, Databricks bundle `databricks/`).

---

## Part A – Architecture diagram specification

### A.1 Layout (left to right, 5 swimlanes)

| Lane | Title on slide | Colour (suggested) | Contains |
|---|---|---|---|
| 1 | Data sources | Grey `#E5E7EB` | Network data feeds (synthetic pack today) |
| 2 | Data platform – Azure Databricks | Navy `#0B1F4D` (white text) | Unity Catalog volumes, Bronze → Silver → Gold, Reference, Eval (locked), SQL warehouse, two jobs (Asset Bundle) |
| 3 | Intelligence layer – Python backend | Blue `#1F4FD8` (white text) | FastAPI, data access layer, 29 evidence tools + 20 query templates, detection, action checker, RAG, LangGraph agent team, Ask agent |
| 4 | AI services | Teal `#0E9384` (white text) | Azure OpenAI: chat model (gpt-5-mini), embedding model (text-embedding-3-small) |
| 5 | Experience layer | Ghost white `#F8F8FF` with blue border | Next.js portal (5 pages), embedded Power BI, NOC engineer |

### A.2 Boxes (components)

| # | Box label | Sub-label (≤ 6 words) | Lane | Technology |
|---|---|---|---|---|
| 1 | Network data feeds | KPIs, alarms, tickets, changes, inventory | 1 | CSV today; streaming in production |
| 2 | Knowledge documents | Release notes, MOPs, post-mortems | 1 | Markdown (12 docs) |
| 3 | UC Volumes | Raw file landing zone | 2 | Unity Catalog volumes |
| 4 | Bronze | 18 raw tables, as delivered | 2 | Delta, `nih_bronze` |
| 5 | Silver | Typed, one clock, deduped, gaps flagged | 2 | Delta, `nih_silver` |
| 6 | Gold | Site/ring health, SW-as-of, mart | 2 | Delta, `nih_gold` (liquid clustering) |
| 7 | Reference | Taxonomy, action catalog, KPIs, queries, KB chunks | 2 | Delta, `nih_reference` |
| 8 | Eval (locked) | Answer key, scoring only | 2 | Delta, `nih_eval`, no agent grant |
| 9 | Jobs | nih_data_foundation, nih_transform | 2 | Databricks Asset Bundle |
| 10 | SQL warehouse | Serverless, read path | 2 | Databricks SQL |
| 11 | FastAPI | REST + SSE streaming | 3 | Python, uvicorn |
| 12 | Data access layer | Read-only, as_of-safe | 3 | databricks-sql-connector / DuckDB fallback |
| 13 | Evidence tools | 29 tools + 20 query templates | 3 | Python, pydantic |
| 14 | Detection | Anomalies → incidents | 3 | Rules + same-hour baselines |
| 15 | Action checker | Coded fix preconditions | 3 | Deterministic rules |
| 16 | Knowledge search (RAG) | Hybrid BM25 + embeddings | 3 | numpy over parquet / Delta |
| 17 | RCA agent team | Supervisor, 7 specialists, judge, arbiter, writer | 3 | LangGraph |
| 18 | Ask agent | Tool-calling chat | 3 | LangGraph ReAct |
| 19 | Azure OpenAI chat | Reasoning and writing | 4 | gpt-5-mini deployment |
| 20 | Azure OpenAI embeddings | Meaning-based search | 4 | text-embedding-3-small |
| 21 | Portal | Overview, Root Cause AI, Ask, Knowledge, BI | 5 | Next.js, Tailwind, shadcn/ui |
| 22 | Power BI | Live dashboards (DirectQuery) | 5 | Power BI PPU, secure embed |
| 23 | NOC engineer | Investigates, approves | 5 | – |
| 24 | Offline fallback | Same answers without cloud | 3 (small box under 12) | DuckDB + parquet export, saved runs |

### A.3 Arrows (connections)

| From | To | Label | Style |
|---|---|---|---|
| 1 Network data feeds | 3 UC Volumes | upload | solid |
| 2 Knowledge documents | 3 UC Volumes | upload | solid |
| 3 UC Volumes | 4 Bronze | Job 1: load | solid |
| 4 Bronze | 5 Silver | Job 2: clean | solid |
| 5 Silver | 6 Gold | Job 2: model | solid |
| 9 Jobs | 4, 5, 6 | orchestrates | dashed |
| 6 Gold + 7 Reference | 10 SQL warehouse | serves | solid |
| 10 SQL warehouse | 22 Power BI | DirectQuery, auto refresh | solid |
| 10 SQL warehouse | 12 Data access layer | read-only SQL, OAuth | solid |
| 12 Data access layer | 13 Evidence tools | as_of-filtered rows | solid |
| 13 Evidence tools | 14, 15, 16 | used by | solid |
| 13–16 | 17 RCA agent team | tool calls | solid |
| 13–16 | 18 Ask agent | tool calls | solid |
| 17 / 18 | 19 Azure OpenAI chat | prompts + evidence | solid, teal |
| 16 | 20 Azure OpenAI embeddings | embed query | solid, teal |
| 11 FastAPI | 21 Portal | REST + live SSE trace | solid, bold |
| 22 Power BI | 21 Portal | embedded BI tab | solid |
| 21 Portal | 23 NOC engineer | investigate, approve | bold |
| 8 Eval | (nothing in lane 3) | **no access** | red dashed, crossed |

### A.4 Callouts (small badges on the diagram)

- **Time-locked:** every tool filters to the replay clock, so the AI cannot see the future (place it on box 12).
- **Cited evidence:** every claim links to an evidence card (box 17).
- **Rules decide fixes:** the AI explains; code decides (box 15).
- **Human in the loop:** approval required (box 23).
- **Answer key isolated:** used only for scoring (box 8).

### A.5 Mermaid version (renders in VS Code / GitHub)

```mermaid
flowchart LR
  subgraph S1["Data sources"]
    SRC["Network data feeds<br/>KPIs · alarms · tickets · changes · inventory"]
    DOCS["Knowledge documents<br/>release notes · MOPs · post-mortems"]
  end

  subgraph S2["Azure Databricks – Unity Catalog"]
    VOL["UC Volumes<br/>raw landing"]
    BR["Bronze<br/>18 raw tables"]
    SI["Silver<br/>typed · one clock · deduped · gaps"]
    GO["Gold<br/>health marts · SW-as-of · topology"]
    REF["Reference<br/>taxonomy · actions · queries · KB chunks"]
    EV["Eval (locked)<br/>answer key"]
    WH["SQL warehouse<br/>serverless"]
    JOBS["Asset Bundle jobs<br/>foundation · transform"]
    VOL --> BR --> SI --> GO
    JOBS -.-> BR & SI & GO
    GO --> WH
    REF --> WH
  end

  subgraph S3["Intelligence layer – Python backend"]
    API["FastAPI<br/>REST + SSE"]
    DAL["Data access layer<br/>read-only · as_of-safe"]
    OFF["Offline fallback<br/>DuckDB + parquet"]
    TOOLS["29 evidence tools + 20 templates<br/>cited Evidence cards"]
    DET["Detection<br/>anomalies → incidents"]
    ACT["Action checker<br/>coded preconditions"]
    RAG["Knowledge search<br/>BM25 + embeddings"]
    RCA["RCA agent team<br/>LangGraph"]
    ASK["Ask agent<br/>tool-calling chat"]
    DAL --> TOOLS
    OFF -.-> DAL
    TOOLS --> DET & ACT & RAG
    TOOLS & DET & ACT & RAG --> RCA
    TOOLS & DET & RAG --> ASK
    RCA & ASK --> API
  end

  subgraph S4["Azure OpenAI"]
    LLM["Chat model<br/>gpt-5-mini"]
    EMB["Embeddings<br/>text-embedding-3-small"]
  end

  subgraph S5["Experience layer"]
    UI["Next.js portal<br/>Overview · Root Cause AI · Ask · Knowledge · BI"]
    PBI["Power BI<br/>PPU · DirectQuery"]
    ENG(["NOC engineer"])
  end

  SRC --> VOL
  DOCS --> VOL
  WH -->|read-only SQL · OAuth| DAL
  WH -->|DirectQuery| PBI
  RCA & ASK --> LLM
  RAG --> EMB
  API -->|REST + live trace| UI
  PBI -->|secure embed| UI
  UI <--> ENG
  EV -. "no access" .-x RCA
```

---

## Part B – Data pipeline flow (Databricks)

```mermaid
flowchart TD
  A["Source CSVs + 12 docs"] -->|just upload-raw · Databricks CLI| B["UC Volumes"]
  B --> J1{{"Job 1: nih_data_foundation"}}
  J1 --> C1["00 setup schemas + volumes"]
  C1 --> C2["01 bronze load<br/>18 tables, all strings, audit columns"]
  C2 --> C3["02 reference load<br/>taxonomy · action catalog · KPIs · queries · doc index"]
  C3 --> C4["03 eval load<br/>answer key → nih_eval (locked)"]
  C4 --> Q1{"Row counts match source?"}
  Q1 -- no --> X1["Job fails"]
  Q1 -- yes --> J2{{"Job 2: nih_transform"}}
  J2 --> D1["10–13 silver<br/>cast types · UTC↔local · dedupe alarms · late-data delay · gap grid · leakage guard"]
  D1 --> D2["20–22 gold<br/>dim_site · dim_cell · topology · fn_csr_sw_asof · KPI facts (counters first) · ring transport · mart_network_health_15m"]
  D2 --> D3["30 data quality + EDA<br/>70 checks · R3 vs R4 sanity"]
  D3 --> Q2{"All checks pass?"}
  Q2 -- no --> X2["Job fails"]
  Q2 -- yes --> E["Gold ready for Power BI + agents"]
  E --> F["just export-parquet → offline DuckDB copy"]
  E --> G["just build-kb → KB chunks + embeddings (Delta + parquet)"]
```

**Talking points**
- Pipelines are code (Asset Bundle): versioned, repeatable, deployable to another workspace by changing the host and catalog.
- KPIs are recomputed **from counters**, never by averaging percentages.
- A **leakage guard** hides the routers' end-of-period software column; software state always comes from history at a given time.

---

## Part C – Request flow: Root Cause AI (what happens after "Investigate")

```mermaid
flowchart TD
  U["Engineer clicks Investigate<br/>(question + replay time + incident)"] --> FE["Next.js Root Cause AI page"]
  FE -->|POST /api/rca/stream| API["FastAPI"]
  API --> BG["Worker thread runs the LangGraph graph<br/>events → queue → SSE"]
  BG --> SUP["Supervisor<br/>detect incident · classify with taxonomy<br/>always add power/weather + events if active"]
  SUP -->|parallel fan-out| R1["Radio agent"] & R2["Transport agent"] & R3["Change agent"] & R4["Power & weather agent"] & R5["Event context agent"] & R6["Core agent"] & R7["Knowledge agent"]
  R1 & R2 & R3 & R4 & R5 & R6 & R7 --> EVS[("Evidence store<br/>cited Evidence cards")]
  EVS --> DIS["Discriminator checklist<br/>same build? control group clean?<br/>onset after change? no loss before?"]
  DIS --> RANK["Evidence judge<br/>ranks hypotheses · 3 votes · majority"]
  RANK --> VAL{"Every claim cites<br/>existing evidence?"}
  VAL -- no --> DROP["Drop uncited claims"] --> ARB
  VAL -- yes --> ARB["Action arbiter<br/>rank_actions + check_action (code)"]
  ARB --> RW["Report writer<br/>summary · evidence · ruled out · actions"]
  RW --> API
  API -->|SSE: trace events live, then report| FE
  FE --> REP["Report panel + full report tabs<br/>Summary · Evidence · Actions · Timeline · Ruled out"]
  REP --> APP{"Engineer approves?"}
  APP -- yes --> DONE["Action approved (human decision)"]
  APP -- no --> REJ["Rejected / investigate further"]
```

**Talking points**
- Specialists run **in parallel**. Each may only use its own tools, with a call budget.
- **The replay time is locked into every tool call**: the model never sees or sets it.
- The judge receives a **coded checklist**, answers 3 times, and the majority wins. That keeps answers stable.
- **Fix eligibility is decided by code**: the model can't promote a blocked action.

### C.1 Sequence view (for engineers in the audience)

```mermaid
sequenceDiagram
  autonumber
  actor Eng as NOC engineer
  participant UI as Next.js portal
  participant API as FastAPI
  participant G as LangGraph graph
  participant T as Evidence tools
  participant DB as Databricks SQL
  participant LLM as Azure OpenAI
  Eng->>UI: Investigate (question, as_of)
  UI->>API: POST /api/rca/stream
  API->>G: start graph (worker thread)
  G->>LLM: Supervisor: classify + dispatch
  par Specialists in parallel
    G->>T: transport.compare_rings(R3,R4) [as_of locked]
    T->>DB: read-only SQL (≤ as_of)
    DB-->>T: rows
    T-->>G: Evidence card (summary, rows, source, window)
  and
    G->>T: changes.get_recent_changes / sw_footprint
    T->>DB: read-only SQL
    DB-->>T: rows
    T-->>G: Evidence card
  and
    G->>T: knowledge.search_knowledge("…7.5.0…")
    T->>LLM: embed query
    T-->>G: Evidence card (KV-001 KI-7712)
  end
  G-->>API: trace events (custom stream)
  API-->>UI: SSE "trace" events (live timeline)
  G->>LLM: Evidence judge ×3 (with checklist)
  G->>T: actions.check_action(STEER-01, RB-01, QOS-01)
  T->>DB: neighbour load, backhaul, alarms, SW history
  G->>LLM: Report writer (cited)
  G-->>API: final state
  API-->>UI: SSE "report"
  UI-->>Eng: Report + Approve / Reject
```

---

## Part D – Request flow: Ask the Network (chat)

```mermaid
flowchart TD
  Q["Engineer types a question"] -->|POST /api/ask · session memory| AG["Ask agent (LangGraph tool-calling)"]
  AG --> PLAN{"Factual lookup or diagnosis?"}
  PLAN -- factual --> TC["Call up to 6 tools<br/>KPIs · compare_rings · alarms · changes · SW footprint<br/>events · weather · power · tickets · incident history<br/>Q01–Q20 templates · knowledge search"]
  TC --> LOCK["as_of locked · read-only · no free-form SQL"]
  LOCK --> ANS["Answer: 2–5 sentences + tables + tools-used chips + follow-up chips"]
  PLAN -- diagnosis --> SYM["Describe symptoms only (no cause label)"] --> SUG["Suggest opening Root Cause AI"]
  TC -- tool error --> SAFE["Say one source failed, continue with others"] --> ANS
```

---

## Part E – Detection and the other screens

```mermaid
flowchart LR
  subgraph Detection["Incident detection (Overview)"]
    K["Site + CSR KPIs at as_of"] --> TH["Absolute health limits<br/>drop < 1% · HO SR > 98% · loss < 0.05% · availability > 99.9%"]
    K --> BL["Same-hour baseline<br/>median of previous 7 days"]
    TH & BL --> AN["Anomalies<br/>drops · RRC · HO · availability · sleeping cell · loss · throughput · traffic+alarm"]
    AN --> GR{"Spans ≥ 3 rings?"}
    GR -- yes --> MW["One market-wide incident + core alarms"]
    GR -- no --> RG["Incidents grouped by ring/area + time"]
    AN --> HL["High load, healthy KPIs → info only, no incident"]
  end
  subgraph Knowledge["Knowledge Base"]
    DQ["Query"] --> BM["BM25 keywords"] & EM["Embedding similarity"]
    BM & EM --> RRF["Reciprocal rank fusion"] --> DF["doc_date ≤ as_of"] --> CARDS["Cards with doc, section, snippet"]
  end
  subgraph BI["BI Dashboards"]
    PB["Power BI report (PPU)"] -->|DirectQuery| GOLD["Gold mart"]
    PB -->|secure embed URL| TAB["Portal BI tab"]
  end
```

---

## Part F – Guardrails summary (one slide)

| Guardrail | How it is enforced | Where |
|---|---|---|
| No peeking at the future | `as_of` bound into every tool; late files, later tickets and changes masked | `tools/asof.py`, `agents/tooling.py` |
| Read-only data access | SQL guard rejects anything but a single SELECT/WITH; write keywords blocked | `data/base.py` |
| No made-up facts | Claims must cite existing evidence IDs; uncited claims dropped | `agents/validators.py` |
| Safe fixes only | Preconditions from the action catalog checked in code | `tools/actions.py` |
| No answer-key access | Eval schema not mapped; a test scans agent code for answer-key literals | `data/tables.py`, tests |
| Stable answers | Discriminator checklist + 3-vote self-consistency | `agents/discriminators.py`, ranker |
| Demo resilience | Offline DuckDB backend, saved runs, BM25-only fallback | `data/duckdb_backend.py`, `/api/rca/cached` |
| Secrets | `.env` only (gitignored), OAuth profile for Databricks | `config/settings.py` |

## Part G – Tech stack (one line each)

- **Data:** Azure Databricks (Unity Catalog, Delta, SQL warehouse, Asset Bundles)
- **Backend:** Python 3.11, FastAPI, LangGraph / LangChain, pydantic v2, databricks-sql-connector, DuckDB, numpy
- **AI:** Azure OpenAI (gpt-5-mini chat, text-embedding-3-small); provider swappable in one setting
- **Frontend:** Next.js (App Router), TypeScript, Tailwind, shadcn/ui, ECharts, Leaflet
- **BI:** Power BI Premium Per User, DirectQuery, secure embed
- **Quality:** ruff, mypy, pytest (344 tests), eslint, evaluation harness against the replay scenarios
