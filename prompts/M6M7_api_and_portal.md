# Claude Code prompt – M6+M7 combined (budget mode): backend API + portal UI

> Run after M5-B lite is committed. Budget rules: no plan mode, one checkpoint at the end, concise output.
> Before pasting, place 1–3 reference screenshots of the desired UI style in `docs/ui_reference/` (optional).

---

Milestone **M6+M7** (budget mode). Work efficiently: no long explanations, no repeated full test runs, and reuse existing code.
Context: `CLAUDE.md`, `docs/02_architecture.md`, `docs/04_demo_storyline.md`, `backend/src/nih/{agents,tools}/**` (public functions
only), the coding-standards skill. Product name: **Network Intelligence Hub** (no HP/QIH/Verizon branding).

## Part 1 – Backend API (FastAPI, `backend/src/nih/api/`)
Endpoints (pydantic response models, CORS for localhost:3000, read-only):
- `GET /api/clock` – default replay as_of plus the list of demo moments (configured list in settings, not eval data).
- `GET /api/overview?as_of=` – KPI cards (open incidents, degraded sites, alarms vs root-cause groups, avg drop %, avg transport loss %),
  a 24 h trend series (market drop % and loss %) and site points (lat, lon, ring, health status) from the gold mart.
- `GET /api/incidents?as_of=` – `detect_anomalies` + `group_incidents`.
- `POST /api/rca/stream` {question, as_of, incident_id?} – **SSE** streaming the M5 trace events, then a final `report` event.
- `GET /api/rca/cached/{name}` – replay a saved run JSON from `data/runs/` with realistic event timing (demo safety, no LLM needed);
  `POST /api/rca/save` saves the last run under a name (e.g. `hero`).
- `POST /api/ask` {question, as_of} – an LLM picks one of the Q01–Q20 templates plus params (structured output), runs
  `run_query_template`, and returns table + summary. No free-form SQL.
- `GET /api/kb/search?q=&as_of=` – `search_knowledge`.
- `GET /api/powerbi/config` – returns the Power BI **secure embed URL** from settings (`NIH_POWERBI_EMBED_URL`), or null.
Tests: a small API test per endpoint with the fake LLM and DuckDB fixtures. Run with `just run-api`.

## Part 2 – Portal UI (Next.js App Router + Tailwind + shadcn/ui, `frontend/`)
Layout like a modern admin dashboard: collapsible left sidebar (sections: Monitoring → Overview, BI Dashboards; Intelligence → Root Cause
AI, Ask the Network, Knowledge Base), top bar with the product name, a **replay clock** picker (date-time plus demo-moment presets) and a
light/dark toggle. Clean cards, rounded corners, subtle borders, a professional palette (deep blue/indigo primary, red/amber/green status).
Responsive; no lorem ipsum.

Pages:
1. **Overview** – 4 KPI cards with status colours; an ECharts line chart (drop % and loss %, 24 h up to as_of); a site map (react-leaflet with
   OpenStreetMap tiles, or an SVG scatter fallback if offline) coloured by health; an incidents table with an **Investigate** button that opens
   Root Cause AI pre-filled.
2. **Root Cause AI** (the hero page) – left: question box + as_of + Run / "Play saved run" buttons; centre: a **live agent timeline** (SSE events
   grouped by agent, with icons, spinner while running, tool calls collapsible); right/bottom when done: a **report panel** with root cause plus a
   confidence badge, a "why this, why not others" discriminator scorecard, evidence cards (summary, mini table, source/time window), dismissed red
   herrings, the recommended action card (approval required, Approve/Reject buttons → local state toast), and rejected actions with failed checks
   shown in red. Markdown export button.
3. **Ask the Network** – chat-style; answers rendered as a table plus a one-line summary, showing which template was used.
4. **Knowledge Base** – search box; results with doc title, section, snippet and doc date; click to view the document.
5. **BI Dashboards** – if `/api/powerbi/config` returns a URL, embed it in an iframe (Power BI "secure embed" – the presenter signs in with
   their PPU account); otherwise a friendly setup note.

Typed API client in `frontend/src/lib/api.ts` (types mirror the backend models); hooks per resource; components stay presentational; the
header comment on each page explains purpose and data source. `npm run lint` and `npm run build` must pass.

## Finish
`just run-api` + `just run-web` work together; README quick-start updated; `docs/03_milestones.md` M6 ✅ M7 ✅. Commit
`feat: M6 API + M7 portal UI` (no push) **without asking**. Reply with only: the endpoint list, page list, how to start, and any known gaps. Stop.
