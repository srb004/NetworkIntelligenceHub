# Claude Code prompt – Milestone M1: Repo foundation

> Paste everything below the line into Claude Code, started in `C:\Users\bharath.sr.lv\Desktop\Verizon_POC`.
> Tip: start in **plan mode** (Shift+Tab twice) so Claude Code shows its plan before touching files.

---

We are starting **Milestone M1 – Repo foundation** of the Network Intelligence Hub project.

**Before doing anything, read:** `CLAUDE.md`, `docs/01_plan.md`, `docs/02_architecture.md`,
`docs/03_milestones.md` (M1 acceptance criteria), and the skills `coding-standards` and
`verizon-rca-project-context` in `.claude/skills/`. Then show me a short plan (files you will create, commands
you will run) and **wait for my approval** before executing.

### Step 0 – Install the Claude Code context (do this first)
The folder `claude_setup/` holds the project's Claude Code settings and skills (they couldn't be written
into `.claude/` directly). Move them into place:
- `claude_setup/settings.json` → `.claude/settings.json`
- `claude_setup/skills/*` → `.claude/skills/*` (4 skills: coding-standards, pace-coding-best-practices,
  telecom-network-analytics, verizon-rca-project-context)
Then delete the now-empty `claude_setup/` folder, and confirm the four skills are listed. If skills don't
load until restart, tell me to restart Claude Code and re-run this prompt from "Goal".

### Goal
Create a clean, production-grade monorepo skeleton with tooling and configuration. No business
logic, data pipelines, agents or UI pages yet. Those are later milestones.

### Tasks
1. **Folder structure** exactly as in `CLAUDE.md` §3: `databricks/`, `backend/`, `frontend/`, `powerbi/`,
   `scripts/`, `tests/eval/`, `docs/adr/`. Add a short `README.md` in each top-level folder explaining its
   purpose, what will live there, and which milestone fills it.
2. **Backend (`backend/`)** – a `uv` project with Python 3.11+, package `nih` under `src/nih/` and subpackages
   `config, data, tools, agents, rag, api, replay` (each with an `__init__.py` that has a module docstring
   describing its role in the flow).
   - Dependencies (pin compatible versions): fastapi, uvicorn[standard], pydantic>=2, pydantic-settings,
     langgraph, langchain, langchain-openai, databricks-sql-connector, duckdb, pandas, sse-starlette, httpx.
     Dev: pytest, pytest-asyncio, ruff, mypy, pre-commit.
   - `nih/config/settings.py`: pydantic-settings `Settings` class with **documented** fields: app env,
     log level, `NIH_DATA_BACKEND` (databricks|duckdb), Databricks host / http_path / token / catalog,
     LLM provider + model name + API key, embedding model, Power BI tenant/client/workspace/report ids,
     replay default as_of (`2026-10-30T19:15:00`). Secrets as `SecretStr`. A cached `get_settings()`.
   - `nih/config/logging.py`: one logging setup (structured, readable format) used everywhere.
   - `nih/api/main.py`: a minimal FastAPI app with `GET /health` returning app name, env, data backend and
     version (no secrets).
   - ruff (lint + format) and mypy (strict-ish) configuration in `pyproject.toml`; pytest config.
   - `backend/tests/test_settings.py` and `test_health.py`.
3. **Frontend (`frontend/`)** – Next.js (App Router) + TypeScript strict + Tailwind + shadcn/ui + ESLint.
   Create only a placeholder home page titled "Network Intelligence Hub", with a comment block explaining
   that the layout comes in M7. Ask me before running any npm installs that need network access.
4. **Root files**
   - `.env.example` listing every variable from Settings with placeholder values and a comment for each.
     Never create or read a real `.env`.
   - `Makefile` (or `justfile` if make is unavailable on Windows; tell me which) with targets:
     `setup`, `lint`, `format`, `typecheck`, `test`, `run-api`, `run-web`.
   - `.pre-commit-config.yaml` (ruff, ruff-format, end-of-file, trailing whitespace, check-added-large-files,
     and a hook that **blocks committing anything under `qih_telecom_synthetic_v1/`**).
   - Root `README.md`: project overview, architecture diagram (copy from docs/02), quick start, milestone table link.
   - `docs/adr/0001-stack-choice.md`: a short ADR recording the stack and the Power BI PPU embedding decision.
5. **Git**
   - `git init` (if not already), confirm `.gitignore` already excludes `qih_telecom_synthetic_v1/`, `*.zip`,
     `.env`, data files.
   - Run `git status` and show me the list of files to be committed. Make sure **no file from
     `qih_telecom_synthetic_v1/` appears**.
   - Ask for my approval, then make the first commit: `chore: M1 repo foundation`. **Do not push.**

### Standards (mandatory)
Follow `.claude/skills/coding-standards/SKILL.md`: module header docstrings, Google-style docstrings,
"why" comments, type hints, logging (no print), no magic numbers, no secrets.

### Verify before reporting
- `uv run ruff check . && uv run ruff format --check . && uv run mypy src && uv run pytest` in `backend/`.
- `uv run uvicorn nih.api.main:app` starts and `/health` responds.
- `npm run lint` and `npm run build` in `frontend/` (if installs were approved).
- `git status` is clean and the reference pack is untracked or ignored.

### Finish
Update the M1 row in `docs/03_milestones.md` to ✅ and mark M2 as ⏳. Then reply with the checkpoint
format from `CLAUDE.md` §7 and **stop**. Do not start M2.
