# frontend/

Next.js (App Router) + TypeScript (strict) + Tailwind + shadcn/ui portal for the Network
Intelligence Hub.

## What's here (M7)

- Sidebar shell (Monitoring: Overview, BI Dashboards; Intelligence: Root Cause AI, Ask the
  Network, Knowledge Base), a top-bar replay clock picker, and a light/dark toggle.
- **Overview**: KPI cards, a 24h drop%/loss% trend chart (ECharts), a site health map
  (react-leaflet over OSM tiles, with a plain SVG scatter fallback when offline), and an
  incidents table ("Investigate" opens Root Cause AI pre-filled).
- **Root Cause AI**: question box + replay clock, a live SSE agent-trace timeline, and the
  final report (root cause, confidence, discriminator scorecard, evidence cards, dismissed red
  herrings, recommended/rejected actions, markdown export). "Play a saved run" replays a cached
  `backend/data/runs/<name>.json` with realistic timing, no LLM call needed.
- **Ask the Network**: chat-style natural-language queries over the approved Q01-Q20 templates.
- **Knowledge Base**: vault search, click a hit to view the full document.
- **BI Dashboards**: embeds the Power BI secure-embed URL via `GET /api/powerbi/config` (M8
  wires up a real report; today it's a friendly setup note until `NIH_POWERBI_EMBED_URL` is set).
- Typed API client (`src/lib/api.ts`, `src/lib/types.ts` mirrors the backend's pydantic models),
  one data-fetching hook per resource (`src/hooks/`), presentational components only.

See `docs/02_architecture.md` for the component layout and `docs/04_demo_storyline.md` for the
intended UI flow and wording.

## Local development

```bash
cd frontend
npm install
npm run dev     # start the dev server -> http://localhost:3000
npm run lint    # eslint
npm run build   # production build / type-check
```

The backend must be running first (`just run-api`, from the repo root) — the portal talks to it
at `http://localhost:8000` by default. Point it elsewhere by setting `NEXT_PUBLIC_API_BASE_URL`
in a `.env.local` (gitignored) file.
