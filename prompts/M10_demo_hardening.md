# Claude Code prompt – M10 demo hardening (budget mode)

> Run with `/model sonnet`, fresh session, no plan mode. Paste everything below the line.
> Before running: start the app once and confirm the hero investigation works in the UI.

---

Milestone **M10 – demo hardening** (budget mode: concise, no long loops, a single report at the end).
Context: `CLAUDE.md`, `docs/04_demo_storyline.md`, `backend/src/nih/api/**`, `frontend/src/app/**`.

Do exactly these, then stop:

1. **Saved demo runs:** add `just save-demo-runs`, which runs the 3 key investigations via the backend code and saves them under fixed
   names using the existing save mechanism: `hero` (Riverside degrading at 2026-10-30 19:15), `steering` ("Should we apply traffic
   steering from the most degraded Riverside site?" at 2026-10-30 21:15), and `early-warning` ("Care reports buffering near Riverside
   East. Anything real?" at 2026-10-28 21:30). The Root Cause AI page gets a "Demo runs" dropdown that replays these via
   `/api/rca/cached/{name}`. Saved runs live in `backend/data/runs/` (gitignored) – document how to regenerate them.
2. **Offline mode check:** with `NIH_DATA_BACKEND=duckdb` and no network to Azure, the UI must still load Overview/KB (BM25-only) and
   replay saved runs. Show a small "Offline – replay mode" badge when the LLM is unreachable (a health probe in `/health`).
3. **Polish (small, only if clearly broken):** loading/empty/error states on every page; the replay clock defaults to 30 Oct 19:15;
   no console errors; `npm run build` passes.
3b. **Visual fixes seen on the live Overview page:**
   - Text renders in a serif fallback font: load a clean sans font via `next/font` (Inter or Geist) and apply it globally.
   - The clock preset label shows "Hero incident (INC-1016)": user-facing labels must not show answer-key IDs or the word "hero". Rename
     the demo moments to neutral names, e.g. "30 Oct 19:15 – Concert night, Riverside", "30 Oct 21:15 – Steering decision",
     "28 Oct 21:30 – Early warning", "17 Oct 21:00 – Busy concert, no fault".
   - **Theme: blue + ghost white**, applied consistently through Tailwind/shadcn theme tokens (one place, no ad-hoc colours):
     page background ghost white `#F8F8FF`; cards white `#FFFFFF` with a subtle blue-grey border `#E3E8F4`; primary blue `#1F4FD8`
     (buttons, active nav item, links, chart line 1); deep navy sidebar `#0B1F4D` with white text and a `#1F4FD8` active pill; headings navy
     `#0B1F4D`; muted text `#5B6B8C`. Status colours: critical `#D92D20`, warning `#F79009`, healthy `#12B76A` (used only for status). Chart
     palette: blue `#1F4FD8`, red `#D92D20`, teal `#0E9384`. Keep a matching dark mode (navy background `#0B1220`, cards `#111A2E`).
     Make the replace-the-black-buttons-with-blue change everywhere (Run investigation, active nav).
   - Add a small "Synthetic demo network" note under the site map (the coordinates sit over a real city).
   - Make each Candidate Incidents row's **Investigate** button obvious (primary style), with the incident's sites and time pre-filled on /rca.
4. **Docs:** `docs/demo_runbook.md` – a 5-minute click-by-click script following `docs/04_demo_storyline.md` (what to click, what to say,
   the backup plan if live AI is slow: use Demo runs), plus the pre-demo checklist (Databricks login `databricks auth login -p CD_Cluster`,
   `.env` set, `just export-parquet` done, `just save-demo-runs` done, `just run-api` + `just run-web`, Power BI signed in). Update the root
   `README.md` quick start, and `docs/03_milestones.md` (M10 ✅; M8 = manual Power BI via secure-embed URL).
5. Commit everything uncommitted (including `justfile` and `docs/ui_reference/`) as `feat: M10 demo hardening + runbook` (no push) **without
   asking**. Reply in ≤ 8 lines: what was added, how to rehearse, any remaining risk. Stop.
