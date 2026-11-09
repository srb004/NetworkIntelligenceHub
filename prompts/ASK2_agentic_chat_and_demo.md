# Claude Code prompt – ASK2: agentic "Ask the Network" + demo readiness (budget mode)

> Run after UI1 is committed. Fresh session, `/model sonnet`, no plan mode. Paste everything below the line.

---

Final build pass (budget mode: concise, one short report). Context: `CLAUDE.md`, `backend/src/nih/api/routers/ask.py`,
`backend/src/nih/tools/{registry,query_library}.py`, `backend/src/nih/agents/{tooling,graph}.py`, `frontend/src/app/ask/**`,
`docs/04_demo_storyline.md`.

## Part 1 – Make "Ask the Network" a real agent (it currently behaves like a rule router)
Observed failures at as_of 2026-10-30 19:15: "What were the most recent incidents?" → Q14, no rows; "Compare transport loss on rings R1
and R2" → Q04, no rows (the template only fits the venue/evening case). One template per question is too rigid.

- Replace the single-template picker with a **small tool-calling agent** (LangGraph prebuilt ReAct or the existing specialist engine)
  that can use **all registered read-only tools** (KPIs, transport, compare_rings, alarms, changes, sw footprint, topology, events,
  weather, power, tickets, care, detect_anomalies/group_incidents, search_knowledge, and the Q01–Q20 templates as tools). Reuse
  `agents/tooling.py` so **as_of stays locked** and every call is logged; budget 6 tool calls; no free-form SQL.
- Conversation memory per chat session (last ~6 turns) so follow-ups like "and for R4?" work.
- Response shape: a short natural-language answer (2–5 sentences, numbers from tools only) + 0–2 result tables + "tools used" chips +
  suggested follow-up questions (3 clickable chips). If data is empty, say why (e.g. "no events before 19:15 today") and suggest a
  better question instead of a bare "No matching data found".
- Strict-schema-safe structured output (no free-form dicts), errors returned as JSON with CORS.
- Unit tests with the fake model (tool selection, as_of lock, empty-result explanation). Manually verify these 6 at 2026-10-30 19:15:
  "What were the most recent incidents?", "Compare transport loss on R1 and R2 over the last 2 hours", "Which routers run 7.5.0?",
  "Which sites are on battery?", "Is there an event at the arena tonight?", "Why is Riverside East degrading?" (short answer + suggest
  opening Root Cause AI).
- UI: chat bubbles with markdown, tables collapsible, tool chips, follow-up chips, a "thinking…" state that shows tool names live
  (reuse the SSE pattern; separator `\n`).

## Part 2 – Demo readiness
1. `just save-demo-runs`: run and save 3 investigations as named demo runs via the existing save mechanism: `concert-night`
   (2026-10-30 19:15 Riverside degrading), `steering-decision` ("Should we apply traffic steering from the most degraded Riverside site?"
   at 2026-10-30 21:15), `early-warning` ("Care reports buffering near Riverside East. Anything real?" at 2026-10-28 21:30). The Root Cause
   AI dropdown lists them by friendly name, hiding raw timestamp files.
2. `/health` reports LLM reachability; the UI shows an "Offline – replay mode" badge when unreachable, and saved runs + KB (BM25) still work.
3. `docs/demo_runbook.md`: a 5-minute click-by-click script following `docs/04_demo_storyline.md` (what to click, what to say, backup:
   saved runs) + a pre-demo checklist (`databricks auth login -p CD_Cluster`, `.env`, `just export-parquet`, `just build-kb`,
   `just save-demo-runs`, `just run-api`/`run-web`, Power BI signed in). Update `README.md` quick start and `docs/03_milestones.md`
   (M6–M10 ✅; M8 = manual Power BI via secure-embed URL in `NIH_POWERBI_EMBED_URL`).

## Part 3 – Two small report polish items (seen in the latest UI test)
1. **Citations:** report text currently shows raw evidence keys inline (e.g. `get_neighbors_with_headroom:MKC021:2026-10-30T21:15:00`).
   Render citations as small numbered chips `[E1]`, `[E2]`… that scroll to or highlight the matching card in the Evidence tab (tooltip =
   evidence title). Do this in the frontend renderer (and/or ask the report writer to emit `[evidence_id]` markers), never by dropping
   citations.
2. The "Save as demo run" field defaults to `hero` → default it to a slug of the demo moment (e.g. `concert-night`). When the clock is on the
   "Steering decision" preset, pre-fill the question "Should we apply traffic steering from the most degraded Riverside site?".

`just lint`, `just typecheck`, `just test`, `npm run lint`, `npm run build`. Commit `feat: agentic ask + demo readiness` (no push) without asking.
Reply in ≤ 8 lines with the 6 manual Ask results (one line each). Stop.
