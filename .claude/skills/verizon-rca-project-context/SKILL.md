---
name: verizon-rca-project-context
description: Project memory for the Verizon network RCA multi-agent demo (LatentView) - QIH telecom synthetic dataset, hero incident, agents, folder and git rules. Load for any Verizon demo, RCA agent, QIH dataset or Verizon_POC work.
---

# Verizon RCA Demo – Project Context

## Engagement
- Client demo for Verizon (mixed tech + business audience). Bharath (LatentView) is taking over from his manager.
- Goal: AI multi-agent root-cause analysis (RCA) for network outages. Agents gather evidence, rank root causes, explain how the fault spread, recommend an action for human approval (TM Forum L3→L4 story).
- Method: PACE (Plan → Analyze → Construct → Execute), step-gated. Stop for approval after each step (see `pace-coding-best-practices`).
- Stack: Python, LangChain + LangGraph, OpenAI API (key from env var only; keep the LLM provider swappable), **Databricks = main data source** (Unity Catalog). Development via Claude Code in the user's working folder. UI: web app with outage alert, topology/map, live agent trace, RCA report.

## Working folder & hard rules
- Working folder (Windows): `C:\Users\bharath.sr.lv\Desktop\Verizon_POC`.
- `qih_telecom_synthetic_v1/` = manager's reference pack (from zip). **Read-only reference. Never modify, never commit, never push.** Add it (and any .zip) to `.gitignore`. Copy data into new project paths or upload to Databricks instead.
- Create everything else in a clean, structured layout (src/, data/, notebooks/, tests/, docs/, configs/). No secrets in files; no `.env` reading into chat.
- Source dataset was built as a re-skin of an HP "Quality Intelligence Hub" (QIH). **Scrub HP / QIH-HP references from anything Verizon-facing.**

## Dataset: qih_telecom_synthetic_v1 (fully synthetic, no PII)
Fictional market MKT-CENTRAL, 50 sites on 5 transport rings (R1–R5), 150 LTE/NR cells, 3–31 Oct 2026, seeded generator (`generator/build_all.py`, env `QIH_OUT`).

| Folder | Content | Databricks target |
|---|---|---|
| bronze/ | 18 CSV tables | `<catalog>.qih_bronze` |
| reference/ | taxonomy (L1/L2/L3 + routed_to_agent), action_catalog (11 actions, risk tier, preconditions, approval), kpi_definitions, query_library (Q01–Q20 approved SQL templates), data_dictionary | reference schema |
| knowledge_vault/ | 12 MD docs (release notes, MOPs, procedures, post-mortems) + `_doc_index.csv` | RAG / vector index |
| eval/ | ground_truth_incidents (15 incidents), replay_scenarios (RS-01..07), ticket_labels, DEMO_SCENARIO_KEY.md | **separate schema agents cannot read** |

Key bronze tables: inventory_sites/cells/transport_nodes/transport_links/sw_history/vendors/cell_neighbors; pm_cell_15min (416k rows, cell×15min); pm_transport_5min (459k, link×5min); fm_alarms (1,198, **UTC**); tt_tickets (67, free text); chg_changes (37) + chg_change_targets (241); fo_dispatches; care_contacts (1,438); ctx_venues/events/weather_hourly.

Realism traps: fm_alarms in UTC, others local EDT (UTC-4, +4h to join); ~0.3% PM rows missing; Vendor B 45-min PM gap 20 Oct; transport 30-min gap 25 Oct; ~1% late PM files; 2% late alarms, 0.5% duplicates; category_reported often wrong; duplicate tickets unlinked; change records usually not linked from tickets; 15% care contacts with no site.

## Hero incident (INC-1016) – the demo story
CSR-OS 7.5.0 router upgrade (CHG-1027-014, 27 Oct, 12 Riverside East / R3 CSRs) has buffer defect KI-7712 that only shows under heavy load. At the 30 Oct sell-out arena concert it causes session drops/slow data; looks like capacity; venue runbook steering (CHG-1030-E01) moves load to MKC025/MKC027 on the same ring and makes them worse. Rollback 31 Oct.
- Replay cut-off: data before **30 Oct 19:15 local (23:15 UTC)** – the hub can answer ~6h before the vendor did.
- Evidence chain: R3 vs R4 control group at same load; same R3 CSRs had no loss at 17 Oct concert on 7.4.2; only change on R3 is CHG-1027-014; Q01 shows 7.5.0 footprint; KV-001 (KI-7712) + KV-004 similar incident; ACT-STEER-01 preconditions fail (targets on R3) → ACT-CSR-RB-01 or ACT-CSR-QOS-01 with transport engineer sign-off.
- Red herrings: thunderstorm watch, MKC044 mains failure (INC-1017, no impact), high PRB, minor queue-drop alarms.
- Precursor INC-1015 (28 Oct) = "catch it early" story (RS-03).

Other ground-truth incidents: INC-1001 battery exhaustion (power), INC-1002 Eastbrook fiber cut (transport), INC-1003 radio unit failure, INC-1004 sleeping cell (KPI-only), INC-1005 storm antenna damage, INC-1006 HO failures after parameter change (change-induced), INC-1007 provider circuit look-alike, INC-1008 GNSS holdover, INC-1009 expected event load (no fault), INC-1010 core AMF overload, INC-1011 HVAC, INC-1013 dirty optic.

Plan scenarios mapping: A fiber cut = INC-1002; B bad config change = INC-1006; C power failure = INC-1001.

## Agent roster implied by taxonomy
ran_agent, transport_agent, change_agent, core_agent, power_weather_agent, event_context_agent, triage; plus steering/action arbitration (action_catalog preconditions), knowledge (RAG over vault), and "Vega" ask-the-network text-to-SQL limited to query_library templates. Supervisor must not let steering win arbitration in the hero case.

## Portal decisions (approved 5 Nov 2026)
- Product name: **Network Intelligence Hub**. Sections: Network Overview, BI Dashboards (Power BI), Root Cause AI (hero), Ask the Network, Knowledge Base, Replay/Settings. Layout follows the reference admin template (left sidebar, KPI cards, charts, tables).
- Stack: Next.js + TS + Tailwind + shadcn/ui | FastAPI + LangGraph + OpenAI | Databricks SQL warehouse (workspace ready) | DuckDB offline fallback.
- Power BI license = **PPU** → embed for your organization (MSAL sign-in, Aad token, PPU workspace). Only LatentView presents; no external users.
- Scope: hero INC-1016 main; A/B/C (INC-1002/1006/1001) + precursor INC-1015 as replays; look-alikes INC-1007/INC-1009.
- Leakage trap: `inventory_transport_nodes.current_sw_build` is end-of-period state; use `inventory_sw_history` as-of.
- Context for Claude Code lives in repo: `CLAUDE.md`, `docs/01–05`, `.claude/skills/*`. Milestones M0–M10 in `docs/03_milestones.md`.

## Evaluation
Use eval/replay_scenarios RS-01..RS-07 (as_of time + prompt + expected root cause + expected action) and ground_truth_incidents as the eval set. Score root cause (L1/L2/L3 + object), action, and avoided actions. Never expose eval/ to agents.
