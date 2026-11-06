---
name: coding-standards
description: Mandatory coding and documentation standards for the Network Intelligence Hub repo (Python backend, LangGraph agents, Databricks SQL, Next.js frontend). Use every time code is written or reviewed.
---

# Coding Standards – Network Intelligence Hub

Goal: anyone (including Bharath, reviewers and Verizon engineers) can open any file and understand
**what it does, why it exists, and where it sits in the end-to-end flow**.

## 1. Universal rules

- Readability over cleverness. No dense one-liners; split into named steps.
- Small, single-purpose functions (aim < 40 lines). Pure functions where possible.
- Names say what things are: `transport_loss_pct`, `fetch_alarms_for_sites`, not `df2`, `do_it`.
- No magic numbers: thresholds go in config (`nih.config`) or a named constant with a comment citing
  the source (KPI definition, action catalog precondition, 3GPP concept).
- Comments explain **why** and **domain meaning**, not syntax.
- Handle errors at boundaries (DB, LLM, HTTP, files) with clear messages; never swallow exceptions.
- Every change ships with tests for core logic, and docs updated if behaviour changes.

## 2. Python

**Module header (required in every .py file):**
```python
"""Transport evidence tools for the RCA agents.

Where this sits in the flow:
    Databricks gold tables -> [this module] -> transport_agent (LangGraph node)

What it does:
    Provides read-only, as_of-safe functions that return transport KPIs
    (loss, utilisation, queue drops) for CSRs and links.

Key domain notes:
    - pm_transport_5min is in local time (EDT); alarms are UTC (normalised in silver).
    - Loss at high utilisation on one ring but not on a peer ring at the same load
      points to a router/software cause rather than capacity.
"""
```

**Function docstrings (Google style, required for public functions):**
```python
def compare_ring_loss(ring_a: str, ring_b: str, as_of: datetime, window_hours: int = 4) -> RingComparison:
    """Compare packet loss between two transport rings at similar utilisation.

    Used by the transport agent to build a control-group argument
    (same load, different behaviour -> not a capacity problem).

    Args:
        ring_a: Ring under investigation, e.g. "R3".
        ring_b: Peer ring used as control, e.g. "R4".
        as_of: Replay clock; no data after this instant is read.
        window_hours: Look-back window.

    Returns:
        RingComparison with per-ring mean loss, utilisation and a verdict string.

    Raises:
        DataUnavailableError: if either ring has no PM rows in the window.
    """
```

**Step comments in longer functions:**
```python
# Step 1 – Pull 5-min transport KPIs for both rings (as_of-filtered).
# Step 2 – Keep only intervals where utilisation is comparable (±10 pp).
# Step 3 – Aggregate counters, then compute loss ratio (never average percentages).
# Step 4 – Build a human-readable verdict for the evidence card.
```

**Other Python rules**
- Python 3.11+, full type hints, `from __future__ import annotations`.
- Data contracts as pydantic v2 models (tool inputs/outputs, API schemas, agent state).
- `logging.getLogger(__name__)`; structured, contextual messages (`incident_id`, `as_of`, `tool`). No `print`.
- SQL lives in `.sql` files or clearly named constants, parameterised – never string-concatenate user input.
- Lint/format: `ruff check`, `ruff format`; type-check: `mypy src`.
- Tests: `pytest`, fixtures with tiny synthetic frames; one test file per module.

## 3. LangGraph / agent code

- One file per agent node; header docstring states: role, inputs read from state, outputs written,
  tools it may call, and what it must NOT do.
- Prompts in `backend/src/nih/agents/prompts/*.md`, versioned, with a header comment of purpose.
- Every tool: typed schema, `as_of` parameter, read-only, returns evidence objects with
  `source_table`, `query_id`, `time_window` so the UI can cite evidence.
- Log every tool call and every state transition (these power the live "agent trace" in the UI).
- Action recommendations must check `action_catalog` preconditions in code (deterministic), not only via LLM.
- Agents never read `qih_telecom_synthetic_v1/eval/`.

## 4. Databricks

- Notebooks/SQL numbered by layer: `01_bronze_load`, `02_silver_*`, `03_gold_*`.
- Each notebook starts with a markdown cell: purpose, inputs, outputs, assumptions, how to rerun.
- Idempotent (overwrite/merge), parameterised catalog/schema via widgets or config.
- Data quality checks (row counts, nulls, duplicates, time-zone sanity) at the end of each layer.

## 5. TypeScript / Next.js

- `strict` TypeScript, no `any`. Components in PascalCase, one component per file.
- Each page/component file starts with a short block comment: purpose, data source (API route), key UX.
- API types generated or mirrored from backend pydantic schemas in `frontend/src/lib/types.ts`.
- Data fetching in hooks (`useIncidents`, `useAgentStream`); components stay presentational.
- Tailwind + shadcn/ui tokens only; design tokens in one theme file; accessible (labels, contrast, keyboard).

## 6. Git hygiene

- Conventional commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`).
- Never stage `qih_telecom_synthetic_v1/`, `*.zip`, `.env`, data extracts, or notebooks with outputs.
- Commit only when Bharath asks; never push without explicit approval.

## 7. Definition of done (per milestone)

Code + docstrings/comments per this skill · tests pass · `ruff`/`mypy` (or `tsc`/`eslint`) clean ·
README/doc updated · checkpoint message with "how to verify" commands.
