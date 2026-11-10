# Claude Code prompt – UI3: report visual polish, container overlaps, PDF export (budget mode)

> Fresh session, `/model sonnet`, no plan mode. Paste everything below the line.

---

Small UI pass (budget mode: concise, one short report). Context: `frontend/src/components/rca/**`, `frontend/src/app/rca/page.tsx`,
the theme tokens in `frontend/src/app/globals.css`. Backend fixes for DuckDB concurrency, the summary "alternative" and word limits
were already applied by Bharath. Don't touch backend logic, except for adding a PDF endpoint if you choose option B in step 3.

1. **Summary cards look like plain bullet lists.** Restyle the 3 summary cards (Root cause · Resolve now · Prevent next time):
   - Each evidence bullet in "Most likely root cause" becomes a small **sub-card**: rounded-lg, 1px border `#E3E8F4`, tinted background
     (very light blue), a left icon (e.g. GitCompare for comparisons, History for baselines, GitCommit for changes, BookOpen for known issues;
     pick by keyword or fall back to a neutral icon), the text, and the `[E#]` citation chips aligned right.
   - "Resolve now": the action name as a prominent title, then three labelled rows (Expected outcome · Verified by · Alternative) as a small
     definition list with muted labels; the approval chip on its own line under the card title (it currently squeezes the "Resolve now"
     heading onto two lines).
   - "Prevent next time": numbered checklist items (1–4) in sub-cards with a ShieldCheck icon.
   - Equal card heights on wide screens, consistent padding (p-5), headings in navy `#0B1F4D`, nothing overflowing its card.
2. **Overlaps / overflow audit:** check every component on the Root Cause AI page and in the report modal at 1280, 1440 and 1920 px widths,
   plus the collapsed rail: no button, chip, select or table may extend outside its container (use `min-w-0`, `shrink-0`, `truncate`,
   `break-words`, `overflow-x-auto` on tables). Trace items must wrap long tool arguments (no horizontal scrollbar in the trace panel).
   Fix what you find, and list each fix in one line.
3. **PDF export instead of MD:** replace the report's "Export" (markdown) with **Export PDF** that produces a clean, branded A4 PDF:
   cover header (Network Intelligence Hub logo and name, report title, replay time, confidence), the 3 summary blocks, then Evidence,
   Actions, Timeline and Appendix, with `[E#]` citations as numbered footnotes and an Evidence list at the end. Page numbers in the footer.
   Option A (preferred, no new backend dependency): a print-optimised route `/rca/report/print` rendered with `@media print` CSS, and the
   button opens it and calls `window.print()` ("Save as PDF"). Option B: generate it in the browser with a small, well-known library. Keep
   the markdown export available as a secondary "Download .md" menu item.

`npm run lint` and `npm run build` must pass. Commit `feat(ui): report card styling, overflow fixes, PDF export` (no push) without asking.
Reply in ≤ 6 lines. Stop.
