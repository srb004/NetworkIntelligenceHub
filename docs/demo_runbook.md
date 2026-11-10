# Demo runbook — Network Intelligence Hub

A click-by-click script for the live ~5-minute demo, following `docs/04_demo_storyline.md`'s
storyline table. Read that doc first for the narrative beats and talking points; this doc is the
mechanical "what to click" companion plus the pre-demo checklist.

## Pre-demo checklist (run the morning of)

Run these in order, from the repo root unless noted:

1. `databricks auth login -p CD_Cluster` — confirm the OAuth profile isn't expired (needed by
   `export-parquet`/`build-kb`/`save-demo-runs`, all of which read live Databricks data).
2. Confirm the repo-root `.env` has a valid LLM key (`NIH_LLM_API_KEY` or the `NIH_AZURE_OPENAI_*`
   set) and `NIH_POWERBI_EMBED_URL` — never print or paste the file's contents anywhere.
3. `just export-parquet` — refresh the DuckDB offline fallback from live Databricks data (needed if
   `NIH_DATA_BACKEND=duckdb` is used for demo-safety, and by `just save-demo-runs`/`just eval`).
4. `just build-kb` — refresh the knowledge-vault RAG index (KI-7712/KV-004 retrieval for the primary scenario
   query depends on this being current).
5. `just save-demo-runs` — regenerate the 3 canonical saved runs (`concert-night`,
   `steering-decision`, `early-warning`) under `backend/data/runs/`. Safe to re-run; overwrites.
6. `just run-api` and `just run-web` in two terminals. Open `http://127.0.0.1:8000/health` and
   confirm `llm_reachable: true` — if it's `false`, the portal's "Offline – replay mode" badge will
   show and only saved-run replay / Knowledge Base search will demo cleanly (see §Backup below).
7. Open the BI Dashboards page (`/bi`) once ahead of time and confirm Power BI is signed in — the
   PPU "secure embed" needs the presenter's own browser session authenticated via the embed URL's
   own auth flow, not a backend-held token.

## Click-by-click script

Mapped to `docs/04_demo_storyline.md`'s 9-step table. Real routes: Overview `/`, BI Dashboards
`/bi`, Root Cause AI `/rca`, Ask the Network `/ask`, Knowledge Base `/kb`.

**Hook (30s)** — spoken intro only, no UI action yet. *"Friday night, a sell-out arena concert,
20,000 fans. Sessions are dropping around the venue. Everyone says capacity. What if the network
could tell you the real cause six hours before the vendor did?"*

**1. Network Overview (`/`)** — use the top-bar clock picker to select the **"30 Oct 18:30 —
Concert starts, degradation begins"** preset. Point at the KPI cards turning amber and the rising
drop-rate/loss trend around Riverside. *"One pane of glass for network health."*

**2. BI Dashboards (`/bi`)** — click "BI Dashboards" in the sidebar. Point at the embedded Power BI
visuals: venue-cluster PRB running high, transport loss rising on the Riverside East ring. *"Live
BI on Databricks — and at first glance it looks like capacity."*

**3. Root Cause AI (`/rca`)** — either click "Investigate" from the Overview incidents table
(pre-fills the question + incident), or move the clock to the **"30 Oct 19:15 — Concert night,
Riverside"** preset and go to `/rca` directly, then click "Run investigation" for a live run.
**Primary backup if the live LLM call is slow or flaky on demo day:** select **"Concert Night —
Riverside Degrading"** from the "Play a saved run" dropdown (friendly names, not raw timestamps)
and click Play — no LLM call, same final report. *"Agents do in 60 seconds what takes a NOC team
hours."*

**4. Evidence** — click "Open full report" → Evidence tab. Show the R3-vs-R4 control-group card
(`compare_rings`), the `CHG-1027-014` change card, and the `KV-001`/`KV-004` knowledge cards.
*"Evidence-backed, cited reasoning."*

**5. Ruled-out alternatives dismissed** — Appendix tab → "Ruled-out alternatives" section. Point out
the inline `[E#]` citation chips in the dismissed-reason text (thunderstorm watch, MKC044 mains
failure, high PRB) — click one to jump to its matching Evidence card. *"It doesn't jump to
conclusions."*

**6. Action arbitration** — Actions tab. Show `ACT-STEER-01` rejected with its failed
preconditions (targets share the defective ring), and `ACT-CSR-QOS-01`/`ACT-CSR-RB-01`
recommended with "transport engineer sign-off" required. Demonstrate the Approve/Reject buttons
(note: local UI state only, no backend write-back — matches the documented M6/M7 scope). *"Safe,
human-in-the-loop autonomy."* **Key outcome**: the arbiter rejecting the "obvious" steering fix.

**7. Catch it early (optional)** — move the clock to **"28 Oct 21:30 — Early warning"** and select
**"Early Warning — Care Reports, 28 Oct"** from the saved-run dropdown, Play. *"Proactive, not
reactive — a weak signal flagged before the sell-out."*

**8. Ask the Network (`/ask`)** — type "Which other routers run 7.5.0?" (or click a follow-up chip
from a prior answer). Narrate the live tool-call chips appearing while the agent is "thinking…",
then the final answer, result table, and 3 follow-up chips. *"Blast-radius awareness — Northgate
pilots exposed."*

**9. Close** — mention the other replay scenarios (fiber cut, config change, power) are answered
correctly too; show the metrics slide if time allows. *"It generalises across failure types."*

## Backup / fallback notes

- **Live LLM slow or the Offline badge is showing:** fall back entirely to saved-run replay for
  Root Cause AI (`GET /api/rca/cached/{name}` never calls an LLM) and Knowledge Base search (BM25
  fallback, independent of the chat model). **Known limitation:** Ask the Network has no saved-run
  replay today — it always needs a live, reachable LLM. If the badge is showing, skip step 8 or
  narrate it as "normally live" rather than attempting it.
- **Power BI fails to load** (auth/session issue): the BI Dashboards page already shows a friendly
  setup note instead of a broken iframe when `NIH_POWERBI_EMBED_URL` is unset or unreachable —
  acknowledge it and move on rather than troubleshooting live.

## Timing guide (~5 minutes)

| Step | Budget |
|---|---|
| Hook | 0:30 |
| 1–2 Overview + BI | 0:45 |
| 3–4 Root Cause AI + Evidence | 1:30 |
| 5–6 Ruled-out alternatives + Action arbitration | 1:15 |
| 7 Catch it early (optional, cut first if short on time) | 0:30 |
| 8 Ask the Network | 0:45 |
| 9 Close | 0:15 |
