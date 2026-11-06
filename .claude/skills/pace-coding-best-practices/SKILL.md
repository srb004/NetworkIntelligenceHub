---
name: pace-coding-best-practices
description: Coding best practices and PACE (Plan, Analyze, Construct, Execute) step-gated workflow for data science / AI solution builds. Use for any build, coding, or demo-tool task, especially the Verizon demo.
---

# PACE Workflow + Coding Best Practices

## Rule 0 — Step-gated working style (always)

1. **Break the problem down** into numbered sub-steps before doing anything.
2. Work **one PACE stage (and one sub-step) at a time**.
3. At the end of each step, give a short **"Done / Outputs / Open questions / Next step"** checkpoint.
4. **Stop and wait for the user's confirmation** before starting the next stage. Never jump ahead to code during Plan, or to execution during Construct.
5. Keep a running task list so progress is visible.

## The PACE stages

### P — Plan (data & problem)
- Business problem statement, target users (e.g., NOC engineer, network planner, exec), success metrics (MTTR, accuracy, time saved).
- Demo storyline: 3–5 minute narrative, the "wow" moment, what the audience must remember.
- **Data plan**: entities, schema, grain (cell × 15-min, subscriber × day…), volume, sources, synthetic vs real, PII handling (synthetic only for demos).
- Scope: in / out, assumptions, risks, timeline.
- Deliverable: a one-page plan + data dictionary. **Gate: user approves.**

### A — Analyze
- Generate / load data; profile it (nulls, ranges, distributions, seasonality, outliers).
- EDA with clear charts; validate domain realism (KPI ranges, busy-hour patterns, correlation of alarms → KPI dips).
- Select approach & models; define evaluation (baseline first).
- Deliverable: EDA notes + chosen approach. **Gate.**

### C — Construct
- Architecture diagram first, then code in small modules.
- Build pipeline → model/logic → API/agent tools → UI.
- Unit tests for core logic; evaluation results vs baseline.
- Deliverable: working code + tests + eval. **Gate.**

### E — Execute
- End-to-end dry run of the demo script; performance and failure-mode checks.
- Package: README, run instructions, demo script, fallback (recorded video / static screenshots).
- Deliverable: demo-ready tool + presentation notes. **Gate: final sign-off.**

## Coding best practices

**Structure**
- Project layout: `data/` (raw, processed), `src/<pkg>/` (config, data, features, models, services, ui), `tests/`, `notebooks/` (exploration only), `README.md`, `pyproject.toml`/`requirements.txt`.
- Notebooks for exploration; production logic lives in importable modules.
- Single config source (YAML/pydantic settings); no hard-coded paths or magic numbers.

**Code quality**
- Python 3.11+, type hints, docstrings on public functions, small pure functions.
- Format/lint: `ruff` (+ `ruff format` or `black`), type-check with `mypy` where useful.
- Clear names (`prb_util_dl`, not `x1`); constants in UPPER_CASE.
- Vectorize with pandas/polars; avoid row loops; prefer DuckDB/SQL for aggregations.
- Logging via `logging` (not print); structured messages with context.
- Explicit error handling at boundaries (I/O, APIs, LLM calls) with retries + timeouts.

**Data & ML hygiene**
- Fixed random seeds; deterministic synthetic data generators.
- Validate schemas (pandera/pydantic) at ingest.
- Time-based train/test splits for time series — no leakage from the future.
- Aggregate counters before computing ratios (telecom KPIs).
- Always compare to a simple baseline; report metrics with context.
- Track experiments (simple CSV/MLflow) and version datasets.

**LLM / agent apps**
- Separate prompts into versioned files/templates; keep system prompt concise and testable.
- Tools with typed schemas; validate tool inputs/outputs; constrain text-to-SQL to read-only, whitelisted tables.
- Ground answers in retrieved data (RAG/tool results) and cite evidence; guardrails for hallucination.
- Human-in-the-loop for any action; log every tool call.
- Build a small eval set (question → expected answer/evidence) and run it on every change.

**Security & compliance**
- Never commit secrets; use env vars / secret manager; never read `.env` or credential files into chat.
- No PII in code, logs, prompts, or demo data — synthetic or hashed only.
- Pin dependencies; review third-party code before running.

**Testing**
- `pytest`; test KPI formulas, data generators, and tool functions with small fixtures.
- Smoke test that runs the whole demo path in < 1 min.

**Demo readiness**
- One-command start (`make run` / `streamlit run app.py`); works offline with cached data.
- Pre-warmed cache for LLM calls used in the scripted demo path; graceful fallback if API slow.
- Clean UI: few screens, clear titles, explained metrics.

## Checkpoint template (use at end of every step)

```
DONE: <what was completed>
OUTPUTS: <files / decisions>
OPEN QUESTIONS: <needed from user>
NEXT STEP: <proposed next step> — waiting for your go-ahead.
```
