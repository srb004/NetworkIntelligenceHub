# Claude Code prompt – UI2: chat bug + full-width chat + Knowledge Base page (budget mode)

> Fresh session, `/model sonnet`, no plan mode. Paste everything below the line.

---

Polish pass (budget mode: concise, one short report). Context: `CLAUDE.md`, `backend/src/nih/tools/detect.py`,
`backend/src/nih/agents/ask_agent.py` + `prompts/ask_agent.md`, `frontend/src/app/{ask,kb}/**`.

1. **Bug – detect_anomalies crashes:** "1 validation error for Anomaly … entity_id Input should be a valid string [input_value=nan]".
   Some anomaly rows (e.g. market-wide/core signals or rows from a NULL join) carry NaN ids. Fix at the source: convert NaN/NA to None before
   building pydantic models (a shared helper used by every tool that builds models from DataFrames), make `entity_id` Optional where a NULL
   is legitimate, and add a unit test with a NaN row. A tool failure must never surface a raw pydantic trace to the user: the ask agent
   should say briefly that one data source failed and continue with other tools.
2. **Incident history questions** ("List the incidents and their severity in the last 10 days of October"): detection only works at one
   instant. Add a read-only, as_of-safe tool `list_incident_history(start, end)` that returns NOC trouble tickets in the window (created ≤
   as_of, masked as usual) grouped by parent/duplicate into incidents: first seen, title, priority as severity (P1 critical … P4 low),
   sites, status as of the clock. Register it for the ask agent, and mention in its description that the window is clipped to the replay clock.
3. **Chat layout:** the chat currently sits in a narrow centred column and the left edge of answers is clipped. Make the Ask page use the
   **full content width** (with comfortable side padding); no horizontal clipping or overflow; tables scroll inside their own card;
   bubbles max ~85% width, the input bar pinned to the bottom spanning the width.
4. **Knowledge Base page:**
   - Before searching, show a header card "How knowledge search works": 3 short steps (documents are split into sections → keyword and
     meaning-based (hybrid) search → only documents published before the replay clock are shown), plus counts (12 documents, N sections,
     types).
   - 6 clickable sample-question chips: "Known issues in CSR-OS 7.5.0", "How to roll back router software", "Preconditions for traffic
     steering", "Past incidents at stadium events", "What to do about a sleeping cell", "GNSS holdover expired".
   - Results as a responsive grid of **square cards**: 4 per row on wide screens (2 on tablet, 1 on mobile), equal heights, each with a
     doc-type badge, title, section, a 3–4-line snippet with the matched words highlighted, and the date; click opens the document in a side
     panel with the matched section scrolled into view. Also show a grid of all 12 documents (same card style) when the box is empty.

`just lint`, `just typecheck`, `just test`, `npm run lint`, `npm run build`. Commit `feat(ui): full-width chat, KB redesign; fix NaN ids,
incident history tool` (no push) without asking. Reply in ≤ 5 lines. Stop.
