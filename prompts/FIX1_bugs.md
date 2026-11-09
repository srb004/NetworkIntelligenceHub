# Claude Code prompt – FIX1: bugs found in the first UI test (budget mode)

> Fresh session, `/model sonnet`, no plan mode. Paste everything below the line.

---

Bug-fix pass (budget mode: concise, fix → verify each → one short report). Context: `CLAUDE.md`, `backend/src/nih/api/**`,
`backend/src/nih/agents/graph.py`, `frontend/src/app/{rca,ask}/**`, `frontend/src/components/overview/site-map*.tsx`.
Bharath tested the UI at http://localhost:3000 with the API on :8000. Fix these 5 bugs, in order:

1. **Root Cause AI shows no live trace.** Clicking "Run investigation" spins forever and the Agent trace panel stays empty; no report
   appears. Diagnose with `curl -N -X POST http://localhost:8000/api/rca/stream -H "Content-Type: application/json" -d "{...}"`
   to see whether events arrive incrementally. Likely causes to check: the graph runs synchronously and blocks the event loop (use the
   async LangGraph stream, or run it in a worker thread feeding an asyncio queue), events aren't flushed (SSE `ping`, no buffering,
   correct `text/event-stream` headers), an exception swallowed in the generator (it must emit an `error` event), or a frontend parser
   mismatch (event names/JSON shape). Requirements: trace events must appear in the UI **within a few seconds** of clicking Run, grouped by
   agent; on failure the UI shows the error message instead of spinning forever; the final `report` event renders the report panel.
2. **Investigate pre-fills an internal ID** ("What is the root cause of CAND-R3-20261030T1915…"). Build a natural-language question from the
   incident instead, e.g. "Sites MKC021–MKC028 on ring R3 show session drops and transport loss since 18:30. What is the root cause and what
   should we do?", and still pass incident_id separately.
3. **Play saved run "hero" → "SSE request failed: 404".** No saved runs exist yet. Replace the free-text box with a dropdown fed by a new
   `GET /api/rca/cached` (list saved runs), disable Play when the list is empty with a hint "Run an investigation, then Save as demo run",
   and add a **Save as demo run** button after a run completes (calls `POST /api/rca/save`).
4. **Ask the Network fails:** backend error `400 Invalid schema for response_format 'AskDecision': In context=('properties','params'),
   'additionalProperties' is required to be supplied and to be false`. Azure strict structured output rejects free-form `dict` fields.
   Change `params` to a list of `{name: str, value: str}` objects (then coerce/validate against the template's typed params), so the
   schema is strict-compatible. Also make every API error return JSON **with CORS headers** (the browser showed only "Failed to fetch"),
   and show the real error text in the chat bubble. Verify "Which other routers run 7.5.0?" returns the 14-CSR table.
5. **Overview map crash:** `Map container is being reused by another instance` / `Cannot read properties of undefined (reading
   'appendChild')` in `site-map-leaflet.tsx`. Load the Leaflet component via `next/dynamic` with `ssr: false`, render only after mount, give
   `MapContainer` a stable unique key, and make it safe under React StrictMode double-mount and fast refresh.

After all 5: `just lint`, `just typecheck`, `just test`, `npm run lint`, `npm run build`. Manually verify 1 and 4 with curl. Commit
`fix: live RCA stream, saved runs, ask schema, map mount` (no push) without asking. Reply in ≤ 8 lines. Stop.
