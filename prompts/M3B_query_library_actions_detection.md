# Claude Code prompt – Milestone M3 Part B: query-library tools, action-precondition checker, anomaly detection

> Prerequisite: M3-A committed. Start Claude Code in `Desktop\Verizon_POC` in **plan mode** and paste everything
> below the line.

---

We are starting **Milestone M3 – Part B** (Construct stage) of the Network Intelligence Hub.

**Read first:** `CLAUDE.md`, `docs/03_milestones.md` (M3), `docs/tools_catalog.md`, `docs/data_dictionary_gold.md`,
`backend/src/nih/tools/{evidence,asof,registry,transport}.py`, `backend/src/nih/config/constants.py`, the reference
files `qih_telecom_synthetic_v1/reference/{query_library,action_catalog,taxonomy,kpi_definitions}.csv`, and the skills
`coding-standards`, `verizon-rca-project-context` and `telecom-network-analytics`. Show me a plan and **wait for
approval**.

Reuse everything from M3-A: `DataBackend`, the read-only guard, `tools/asof.py`, `Evidence`/`ToolResult`, logging and
the registry. **Do not** read `nih_eval` or `qih_telecom_synthetic_v1/eval/` from any `src/` code.

### Part 1 – Approved query templates ("Ask the Network") – `tools/query_library.py`
- Port Q01–Q20 from `reference/query_library.csv` into a version-controlled
  `backend/src/nih/tools/queries/query_library.yaml`. Each entry has: id, question, description for an LLM,
  typed parameters (name, type, allowed values or regex, required), SQL **rewritten against our logical gold/silver
  names** (the source SQL uses bronze names and `:param` syntax), as_of handling, and a result-to-summary hint.
- Every template must apply the same as_of rules as the M3-A tools (call `asof.py` helpers, or embed equivalent
  predicates, and test them). Templates are the **only** SQL the "Ask the Network" path may run; there is no free-form
  SQL.
- `run_query_template(query_id, params, as_of) -> ToolResult`. It validates params with pydantic (reject unknown or
  ill-typed params with a clear error), binds them, runs through the read-only guard, and returns `Evidence` with
  `query_id` set.
- `list_query_templates()` returns id, question and params, for the M5 router and the M9 UI.
- Tests: every template runs on DuckDB fixtures. Integration at hero as_of `2026-10-30 19:15`: Q01 (build 7.5.0) →
  14 CSRs; Q04 → R3 loss ≫ R4; Q13 → R3 ring members; Q10 for MKC021 → neighbours incl. MKC025/MKC027 with their
  backhaul utilisation; Q15 → R3 CSRs reached similar util on 17 Oct with ~0 loss; Q02 → CHG-1027-014 present and
  CHG-1030-E01 absent.

### Part 2 – Deterministic action-precondition checker – `tools/actions.py`
This is the demo's safety story: the system must reject the "obvious" traffic-steering fix in code, not by LLM opinion.
- Load the action catalog (`nih_reference.action_catalog`). For each action_id, implement explicit precondition
  evaluators that turn the catalog's text into named, testable checks. Every check returns
  `{name, rule_text (verbatim from the catalog), observed_value, threshold, passed, evidence_id}`.
  - **ACT-STEER-01:** target neighbours PRB < 70%; target sites' backhaul utilisation < 60%; no open transport alarms
    on target CSRs; blast radius ≤ 6 cells. Also report as information whether targets share the source's ring and
    CSR build.
  - **ACT-CSR-RB-01:** a previous build exists in the software history (assumption: this means it is present on the
    standby partition; document it); batch ≤ 12 CSRs; "avoid peak unless impact is ongoing" → a **warning**, not a
    failure, if as_of is in the busy hour and impact is ongoing.
  - **ACT-CSR-QOS-01:** targets run build 7.5.0; batch ≤ 12 CSRs.
  - **ACT-RAN-REVERT-01:** a recent RAN parameter change exists on the target cells/sites.
  - **ACT-GEN-01:** site is on battery (mains-failure alarm active).
  - **ACT-PROV-TKT-01:** affected link is a leased circuit (has circuit_provider).
  - **ACT-CELL-RST-01, ACT-DISPATCH-01, ACT-CORE-ESC-01, ACT-CAP-TEMP-01, ACT-MONITOR-01:** implement what the catalog
    states; MONITOR is always eligible.
- `check_action(action_id, targets, as_of, context) -> ActionAssessment`: eligible (bool), failed_checks, warnings,
  risk_tier, approval_required (verbatim), blast_radius_limit, verification, rollback, procedure_doc_id, plus Evidence.
- `rank_actions(root_cause_l3, targets, as_of)`: candidate actions for a root-cause type (via the taxonomy domain
  mapping plus the catalog), each assessed, and eligible ones ordered by risk_tier.
- Thresholds live in `constants.py` with source comments citing `action_catalog.csv` (some already exist from M3-A;
  reuse them).
- Tests (integration):
  - At `2026-10-30 21:15` (RS-02): ACT-STEER-01 from MKC021 to MKC025 and MKC027 → **not eligible**, with the
    backhaul and/or transport-alarm checks failing, and an info note that the targets share ring R3 and build 7.5.0.
  - At `19:15`: ACT-CSR-RB-01 for the 12 R3 CSRs → eligible (previous build 7.4.2 exists), approval "Transport engineer
    sign-off + emergency CAB", with a peak-hour warning. ACT-CSR-QOS-01 → eligible.
  - At `2026-10-14 18:30` (look-alike INC-1007): ACT-CSR-RB-01 on R5 CSRs → not eligible (no newer build to roll back
    from); ACT-PROV-TKT-01 on LNK-AGG-R5-UP → eligible.

### Part 3 – Anomaly / incident detection – `tools/detect.py`
- `detect_anomalies(as_of, lookback_minutes=60)`: per site and per CSR, compare current KPIs with (a) absolute health
  thresholds and (b) a same-hour baseline from the previous 7 days (median, as_of-safe). Signals: session drop rate,
  RRC/HO success, cell availability, traffic collapse (sleeping cell: volume < ~10% of baseline at 100% availability),
  transport loss / queue drops / CRC / link down, UL noise. Thresholds in `constants.py`, citing
  `kpi_definitions.csv` or the telecom skill rules of thumb (drop < 1%, HO SR > 98%, availability > 99.9%,
  loss floor 0.05%).
- `group_incidents(anomalies)`: cluster anomalous sites by ring/area and time into **candidate incidents** (generated
  id, start time, sites, ring, top symptoms, severity). High PRB alone with healthy KPIs → an informational
  "high load, no degradation" item, **not** an incident (look-alike INC-1009).
- Integration tests: 19:15 on 30 Oct → incident clustered on the R3 venue sites; 17 Oct 21:00 → only "high load, no
  degradation"; 9 Oct 09:00 → sleeping cell MKC038-CL; 6 Oct 11:00 → MKC048–050 transport outage; 13 Oct 08:00 →
  Northgate HO-success drop; 4 Oct 17:00 → MKC006 cells out of service.
- An analyst-only script `tests/eval/detection_report.py` (the only place allowed to read the eval answer key)
  scores detection recall against all ground-truth incidents and prints a table. Run it and include the table in the
  checkpoint.

### Registry and docs
Register all new tools in `registry.py` with LLM-facing descriptions. Update `docs/tools_catalog.md`, `docs/02_architecture.md`
and `docs/03_milestones.md` (M3 ✅, M4 ⏳).

### Verify and finish
`just lint`, `just typecheck`, `just test`, `just test-integration` all green, plus the detection report. Propose the commit
`feat(backend): M3-B query library, action checker, anomaly detection` and wait. Do not push. Reply with the checkpoint
format (include the RS-02 steering-rejection output and the detection recall table) and **stop**.
