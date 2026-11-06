# CLAUDE.md — Network Intelligence Hub (Verizon RCA Demo)

You are building, with Bharath (LatentView), a production-grade demo portal for Verizon:
an **AI multi-agent Root Cause Analysis (RCA)** tool for network outages, plus embedded
**Power BI** monitoring, on **Databricks** data. Read this file fully before any work.

## 1. Where the context lives (read before coding)

| File | Read when |
|---|---|
| `docs/01_plan.md` | Always – problem, scope, success metrics |
| `docs/02_architecture.md` | Any backend / frontend / Power BI work |
| `docs/03_milestones.md` | Always – current milestone, status, acceptance criteria |
| `docs/04_demo_storyline.md` | UI / agent output wording, demo flow |
| `docs/05_data_plan.md` | Any data, SQL, Databricks or agent-tool work |
| `.claude/skills/verizon-rca-project-context/` | Dataset, hero incident, agent roster, hard rules |
| `.claude/skills/telecom-network-analytics/` | Telecom KPIs, network domain logic |
| `.claude/skills/coding-standards/` | **Every time you write code** |
| `.claude/skills/pace-coding-best-practices/` | Workflow (PACE, step gates) |

Reference pack (read-only): `qih_telecom_synthetic_v1/` – README, `reference/`, `knowledge_vault/`, `bronze/`.

## 2. Hard rules (never break)

1. `qih_telecom_synthetic_v1/` is the manager's **read-only reference**. Never edit, move, delete,
   `git add`, commit or push it (or any `*.zip`). It is in `.gitignore`. Copy what you need.
2. `qih_telecom_synthetic_v1/eval/` is the **answer key**. Agents, tools, prompts and the
   portal must never read it. Only `tests/eval/` harness code may use it, to score results.
3. No secrets in code, logs, prompts or chat. Use environment variables via `.env` (gitignored)
   and keep `.env.example` with placeholder names only. Never print or read `.env` contents.
4. No PII. The data is synthetic; keep it that way.
5. No HP / "QIH" / "Quality Intelligence Hub" wording in anything user-facing. Product name:
   **Network Intelligence Hub**. No Verizon logo or trademarks unless Bharath says so.
6. Work **one milestone at a time** (see `docs/03_milestones.md`). Finish, verify, report with the
   checkpoint template, then **stop and wait** for Bharath's go-ahead.
7. Ask before: adding a new major dependency, changing architecture, deleting files, or any git push.

## 3. Repository layout (target)

```
Verizon_POC/
├── CLAUDE.md                  # this file
├── .claude/                   # Claude Code settings + project skills
├── docs/                      # plan, architecture, milestones, storyline, data plan, ADRs
├── qih_telecom_synthetic_v1/  # READ-ONLY reference pack (gitignored)
├── databricks/                # notebooks / SQL / jobs: bronze → silver → gold, vector index
├── backend/                   # FastAPI + LangGraph agents (Python package: nih)
│   ├── src/nih/{config,data,tools,agents,rag,api,replay}/
│   └── tests/
├── frontend/                  # Next.js + TypeScript + Tailwind + shadcn/ui portal
├── powerbi/                   # PBIP project, DAX notes, embed setup guide
├── scripts/                   # one-off helpers (upload, seed, run demo)
└── tests/eval/                # RCA evaluation harness (RS-01..RS-07)
```

## 4. Stack

- Python 3.11+, `uv` for env/deps, FastAPI, LangChain + **LangGraph**, OpenAI (provider swappable via config),
  `databricks-sql-connector`, pydantic v2 / pydantic-settings, pytest, ruff, mypy.
- Next.js (App Router) + TypeScript (strict) + Tailwind + shadcn/ui, ECharts, React Flow, `powerbi-client-react`, MSAL.
- Databricks Unity Catalog + SQL warehouse (main source). DuckDB only as offline fallback.
- Power BI **Premium Per User** → "embed for your organization" (user owns data, Entra ID sign-in, Aad token).

## 5. Data rules (summary — details in docs/05_data_plan.md)

- `fm_alarms` timestamps are **UTC**; all other tables are **local EDT (UTC-4)**. Normalise in silver.
- Every agent tool takes an `as_of` timestamp and must never return data after it (replay safety).
- Aggregate counters first, then compute ratios (never average percentages).
- Text-to-SQL is limited to the approved templates in `reference/query_library.csv` (read-only SQL).

## 6. Coding standards (summary — full rules in the coding-standards skill)

Code must be readable by someone new to the project. Every module starts with a header docstring
(purpose, where it sits in the flow, inputs/outputs). Every public function has a Google-style
docstring. Long functions use numbered step comments. Comments explain **why**, not what.
Type hints everywhere, `logging` not `print`, small functions, config not magic numbers, tests for
core logic.

## 7. Checkpoint format (end of every milestone / sub-step)

```
DONE: <what was completed>
OUTPUTS: <files created/changed>
HOW TO VERIFY: <commands Bharath can run>
OPEN QUESTIONS: <anything needed>
NEXT STEP: <proposal> — waiting for go-ahead.
```
Also update the milestone status table in `docs/03_milestones.md`.
