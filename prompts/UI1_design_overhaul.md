# Claude Code prompt – UI1: design overhaul + map fix (budget mode)

> Fresh session, `/model sonnet`, no plan mode. Paste everything below the line.

---

UI overhaul (budget mode: concise, one short report at the end). Context: `CLAUDE.md`, `frontend/src/**`, `docs/ui_reference/`.
The portal works end to end; now it must look like a polished enterprise product, **not a generic AI-generated template**.

1. **Map crash (7 dev-overlay issues):** react-leaflet throws "Map container is being reused" / "reading 'appendChild'" /
   "reading '_targets'" when Next.js 16 hides and re-shows the page (cacheComponents/Activity) and under StrictMode. Replace react-leaflet
   with **imperative Leaflet** inside one client component: create the map in `useEffect` on a ref'd div, add tiles and circle markers,
   and call `map.remove()` in the cleanup; guard against double init. Keep the SVG fallback for offline. Zero console errors when switching
   tabs repeatedly.
2. **Brand:** a simple original logo for **Network Intelligence Hub** – an inline SVG mark (e.g. a hexagon or radar of connected nodes in
   blue), used in the sidebar header (full name + mark; mark only when collapsed) and as the favicon (`app/icon.svg`).
3. **Theme: blue + ghost white**, via Tailwind/shadcn CSS variables only (one place):
   background `#F8F8FF`; cards `#FFFFFF` with border `#E3E8F4` and a very soft shadow; primary `#1F4FD8` (all primary buttons including
   Run investigation, the active nav item, links, focus rings); sidebar deep navy `#0B1F4D` with white text and a `#1F4FD8` active pill;
   headings `#0B1F4D`; muted text `#5B6B8C`; status: critical `#D92D20`, warning `#F79009`, healthy `#12B76A` (status only). Chart palette:
   `#1F4FD8`, `#D92D20`, `#0E9384`. Matching dark mode (bg `#0B1220`, cards `#111A2E`). Font: **Inter** via `next/font`, applied globally
   (fixes the current serif fallback); tabular numbers for KPIs.
4. **Overview KPI cards – redesign** (drop the thick coloured left border, which reads as an AI template): a small label at the top, a large
   number, a small coloured status chip ("Critical", "Watch", "Normal"), a delta vs the same hour yesterday (▲/▼ with %), a tiny
   sparkline of the last 6 h, and the icon in a soft tinted circle. Consistent heights, generous spacing.
5. **Root Cause AI – readable report:**
   - After a run completes, collapse the Investigate and Agent-trace panels into a slim left rail (expandable), and give the **report the
     main width**.
   - Add an **"Open full report"** button that opens a large modal/sheet (90 vw) or the route `/rca/report`, with **tabs**: Summary ·
     Evidence · Actions · Timeline · Ruled out. Summary = root cause, confidence badge, 3–5 bullet "key findings" (not one long paragraph),
     and the discriminator scorecard as a ✓/✗ checklist. Evidence = cards (title, one-line summary, mini table, source + time window).
     Actions = the recommended action card (approval required, Approve/Reject) and rejected actions with failed checks in red. Timeline =
     the agent trace. Ruled out = dismissed red herrings with reasons.
   - Body text max-width ~75 characters, 15–16 px, line-height 1.6; no horizontal scrolling.
6. **Labels & copy:** demo-moment presets get neutral names ("30 Oct 19:15 – Concert night, Riverside", "30 Oct 21:15 – Steering decision",
   "28 Oct 21:30 – Early warning", "17 Oct 21:00 – Busy concert, no fault"); never show "Hero" or INC/RS IDs in the UI; hide internal
   candidate IDs (show "Incident: Riverside East · 8 sites · since 18:30" instead); add a "Synthetic demo network" note under the map.
   Make the Investigate button in Candidate Incidents a primary button.

`npm run lint` and `npm run build` must pass. Commit `feat(ui): brand, blue theme, KPI redesign, readable report, map fix` (no push)
without asking. Reply in ≤ 6 lines. Stop.
