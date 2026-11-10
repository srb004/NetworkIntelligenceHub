# Claude Code prompt – REPORT3: manager review (story-first report, appendix, timeline conclusions, evidence quality, more KB docs)

> Fresh session, `/model sonnet`, no plan mode. Paste everything below the line.
> Reference: a real exported report showing the problems is in `docs/review/report_concert_night_before.md` (copy of the user's
> export `CAND-R3-20261030T1915.md`).

---

Manager-review pass (budget mode: concise, one short report at the end). Context: `CLAUDE.md`,
`backend/src/nih/agents/{state,discriminators,graph}.py`, `backend/src/nih/agents/nodes/{supervisor,_specialist_base,transport_agent,change_agent,knowledge_agent,hypothesis_ranker,report_writer}.py`,
`backend/src/nih/agents/prompts/*.md`, `backend/src/nih/tools/{transport,changes}.py`, `frontend/src/components/rca/**`,
`scripts/build_kb_index.py`, `docs/review/report_concert_night_before.md`.
Rules: no answer-key literals in agent code or prompts (the scan test must stay green); never read `qih_telecom_synthetic_v1/eval/`.

## 1. Story-first report: exactly 3 things up front
Managers found the summary messy. Change the `RCAReport` schema and `report_writer` so the **Summary** is exactly three short blocks:
1. **Most likely root cause:** one sentence + confidence + the 3 strongest pieces of evidence as short bullets with numbers
   (e.g. "R3 loss 2.9% vs R4 0.01% at similar load [E1]").
2. **How to resolve it now:** the recommended action, who must approve, expected outcome and how success is verified (from the
   action catalog's verification text), plus the alternative (e.g. rollback) in one line.
3. **How to handle it in the future:** 3–4 prevention bullets derived from the evidence and the catalog/knowledge (e.g. check vendor
   known issues before upgrades, pilot under peak load not only low load, add a pre-event backhaul headroom check before steering,
   alert on the queue-drop precursor signal). General reasoning only; no answer-key specifics.
Each block ≤ 70 words, plain English, citations as `[E#]` chips (never raw evidence ids in any text: summary, timeline, appendix or the
markdown export; the export uses numbered footnotes `[1]` with an Evidence list at the end).

## 2. Tabs and appendix
Report tabs: **Summary · Evidence · Actions · Timeline · Appendix**.
- Evidence: only evidence cited by the top hypothesis or the actions, ordered by importance; the rest goes to the appendix.
- Actions: recommended action card (approve/reject) + the rejected/blocked actions with failed checks.
- **Appendix** (collapsible sections): ruled-out alternatives (red herrings), **inconclusive and rejected hypotheses**, the full
  discriminator scorecard, other evidence, and raw run metadata (models, votes, tokens, latency). Nothing inconclusive or rejected appears
  outside the appendix.
- Summary page layout: three cards side by side on wide screens (Root cause · Resolve now · Prevent next time), stacked on narrow
  screens, with the confidence badge and the recommended action's approval chip. Export to markdown follows the same order (3 blocks
  first, then Evidence, Actions, Timeline, Appendix).

## 3. Timeline = what each agent concluded
For every tool call in the trace show one line: `Agent → tool → conclusion`, e.g. "Transport agent → compare_rings(R3, R4) → R3 loses
2.9% at 85–95% util while R4 loses 0.01% at the same load". Build the conclusion deterministically from the tool's `Evidence.summary`
(and, when a specialist finding cites that evidence, the finding's claim). No extra LLM call. Keep the existing grouped view, add this
one-liner under each tool call in the live trace and in the report's Timeline tab.

## 4. Evidence quality fixes (the exported report shows these real problems)
a. **Wrong timeline time:** the report says CHG-1027-014 was applied "2026-10-30 19:00" (it ran 27 Oct 01:08–02:40). Timeline entries
   must use event times from the evidence rows (change actual_start, alarm raised time, KPI interval), never the evidence id's as_of
   stamp. Add a validator that drops/corrects timeline entries whose time isn't present in the cited evidence rows.
b. **Control group missing:** `compare_rings` was never called, so the key proof was absent and the scorecard said "unknown". When the
   supervisor's triage points at transport/ring-scoped degradation, run a deterministic **core evidence pack** before or alongside the
   LLM specialists: `compare_rings(affected ring, the peer ring with the most similar utilisation at as_of)`, `get_csr_transport` on the
   affected CSRs, `get_recent_changes` on the affected ring (7 days), `get_sw_state`/`get_sw_footprint` for the affected CSRs' build,
   `utilisation_history` (see c), and `search_knowledge` built from symptoms + the affected build/version.
c. **Wrong baseline:** `utilisation_history` compared against 23 Oct at 38.9% util, which proves nothing. It must look back before the
   most recent software change on those nodes and find the intervals where utilisation reached a **comparable level** (within ±10 pp of
   the current peak), reporting the loss at those times. If none exist, say so.
d. **Discriminator bugs:** `preceding_software_change` returned *fail* even though the software history shows CHG-1027-014 moved those
   CSRs to the current build before the onset. Use software history (effective_from + change_id) rather than change-summary keywords.
   `matching_known_issue` must use the knowledge results already in the evidence store. Checks for other causes must require
   cause-specific evidence: e.g. `loss_of_signal_on_multiple_nodes` reported 14 nodes, which looks like counting the whole window or wrong
   alarm types; it must count only LOS/link-down alarms active at as_of on distinct nodes. Add unit tests for each fix.
e. Re-run the hero investigation (`just rca "Riverside cluster is degrading during the concert. What is the root cause and what should we
   do?"`) and confirm: compare_rings evidence present; the baseline is the 17 Oct-type comparable load; the software-defect checks pass;
   KI-7712 appears in the evidence; the timeline shows the change at 27 Oct 01:08. Then re-save the demo runs (`just save-demo-runs`).

## 5. More knowledge documents for RAG (8 new docs)
Create `knowledge_extra/` at the repo root (**do not modify `qih_telecom_synthetic_v1/`**) with 8 realistic, vendor-neutral Markdown
documents in the same style as the vault (title, metadata line, headings, at least one table where natural), plus `_doc_index.csv` with
doc_id KV-101…KV-108, doc_type, owner and doc_date (all dated between Jan and 15 Oct 2026):
KV-101 Fiber cut response runbook · KV-102 Leased circuit / provider escalation procedure · KV-103 Site power and battery management
guide · KV-104 HVAC and thermal alarm handling · KV-105 Core network (AMF/MME) overload playbook · KV-106 Mobility (handover) parameter
change guideline with rollback · KV-107 Optical transceiver cleaning and CRC troubleshooting · KV-108 Major-event network readiness
checklist (pre-event backhaul headroom, steering preconditions, monitoring).
They must not mention CSR-OS 7.5.0, KI-7712 or any specific incident from the dataset. Extend `scripts/build_kb_index.py` to index both
folders, then rebuild (`just build-kb`) and add retrieval-quality cases for 3 of the new docs to `kb_queries.yaml`. The hero query must
still return KV-001 KI-7712 in the top 3.

## Finish
`just lint`, `just typecheck`, `just test`, `just test-integration` (if it runs), `npm run lint`, `npm run build`. Save a fresh export of
the hero report to `docs/review/report_concert_night_after.md`. Commit `feat(report): story-first summary, appendix, timeline
conclusions, evidence-pack fixes, 8 KB docs` (no push) without asking. Reply in ≤ 8 lines: the new 3-block summary text of the hero run,
and the hit@3 table. Stop.
