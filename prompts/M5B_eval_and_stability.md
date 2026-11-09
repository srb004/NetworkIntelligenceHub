# Claude Code prompt – Milestone M5 Part B: evaluation harness, answer stability, red-herring coverage

> Prerequisite: M5-A committed. Real Azure OpenAI calls: about 7 scenarios × 3 runs. Expect a few dollars at most;
> show me the estimated call count before the first full run.
> Start Claude Code in `Desktop\Verizon_POC` in **plan mode** and paste everything below the line.

---

We are starting **Milestone M5 – Part B** (Construct stage): make the RCA agent team **measurably correct and stable**.

**Read first:** `CLAUDE.md`, `docs/02_architecture.md` (agent section), `docs/03_milestones.md` (M5), `docs/04_demo_storyline.md`,
`backend/src/nih/agents/**` (all nodes, prompts, state, validators), `backend/src/nih/tools/{actions,detect}.py`,
`backend/tests/test_hero_rca_integration.py`, `qih_telecom_synthetic_v1/reference/taxonomy.csv`, and the skills `coding-standards`,
`verizon-rca-project-context` and `telecom-network-analytics`. Show me a plan and **wait for approval**.

### Known weaknesses from M5-A (what this milestone fixes)
1. **Unstable root cause:** repeated hero runs sometimes rank "Degraded optic / CRC errors" or "Provider circuit degradation"
   above the correct "Software defect - QoS/queuing".
2. **Red herrings not examined:** power_weather_agent was skipped, so the thunderstorm watch and the MKC044 mains failure were
   never checked or dismissed. The hero test doesn't assert red-herring coverage or the 17-Oct no-loss baseline.
3. No token/cost instrumentation; about 114 s per run.

### Anti-cheating rule (hard)
Improvements must be **general reasoning**, never answer-key specifics. No incident IDs, scenario IDs, specific site/ring/CSR
names, change IDs, build numbers or KI numbers in `backend/src/nih/agents/**` code or prompts. Add a unit test that scans those
files and fails on patterns like `INC-\d+`, `RS-\d+`, `MKC\d{3}`, `CHG-\d`, `KI-\d+`, `\bR[1-5]\b`, `7\.5\.0`, `7\.4\.2`
(document any justified exception explicitly). The eval answer key is read **only** by `tests/eval/`.

### Part 1 – Evaluation harness – `tests/eval/run_eval.py` + `just eval`
- Inputs (the only code allowed to read them): `qih_telecom_synthetic_v1/eval/replay_scenarios.csv` (RS-01..RS-07: as_of, prompt,
  incident_id, expected root cause, expected action, notes) and `ground_truth_incidents.csv` (L1/L2/L3, root-cause object, correct
  action, actions_to_avoid, red_herrings, key_evidence).
- Run each scenario **N times** (`--runs 3`, default 3; `--scenarios RS-01,RS-02` filter) through `run_investigation(question, as_of)`
  with the DuckDB backend.
- Score each run:
  - root cause L1, L2, L3 match; root-cause object match (fuzzy: build/change/link/site mentioned in the hypothesis object);
  - recommended action ∈ expected (e.g. "ACT-CSR-RB-01 (or ACT-CSR-QOS-01)");
  - **no action from actions_to_avoid recommended** (zero tolerance; report separately);
  - red herrings: each ground-truth red herring explicitly dismissed (keyword match: weather/storm, mains/power + site, PRB/capacity);
  - citation integrity 100% (every claim → existing evidence_id), no evidence later than as_of;
  - latency and tokens/cost (from LangChain usage metadata; add instrumentation in the graph and expose it in the run result and trace).
- Output: `docs/eval/eval_report_<date>.md` (committed: a per-scenario table, stability = share of runs agreeing on L3, aggregate
  scores, failures with the top-hypothesis rationale) plus raw JSON in `data/eval/` (gitignored).
- Scenario semantics the graph must handle (general capability, not special-casing):
  - **"Should we apply action X?"** questions (RS-02): the supervisor detects a proposed action in the question; the arbiter runs
    `check_action` on it explicitly and the report answers yes/no with the failed checks, plus the recommended alternative.
  - **"No fault" conclusions** (RS-04 high load, healthy KPIs): the ranker may conclude "Expected event load - no fault", and the
    arbiter recommends ACT-MONITOR-01.
  - **Weak-signal / early-warning** questions (RS-03): the ranker may report a low-severity precursor with ACT-MONITOR-01 and a risk flag.
  - **Discovery questions** with no incident given (RS-06 "Any cells not carrying traffic?"): the supervisor uses detection first.

### Part 2 – Stability improvements (general, explainable)
1. **Discriminator checks (deterministic, in code)** – new `agents/discriminators.py`: for each candidate L3 in the taxonomy, a
   documented checklist computed from the evidence store, for example:
   - *Software defect*: affected CSRs ⊆ one build's footprint; a peer group at comparable utilisation is clean (control group);
     the onset follows the software change; no comparable loss on the same CSRs at similar load before the change; a matching known issue in the knowledge base.
   - *Degraded optic / CRC*: CRC errors rising on one specific link, roughly independent of load; Rx-power/optic alarms.
   - *Provider circuit*: loss on a leased aggregation uplink across all its sites regardless of each CSR's utilisation; circuit_provider present.
   - *Fiber cut*: link down / LOS on several CSRs at the same second; topology spur.
   - *Capacity / expected load*: high PRB with healthy drop/loss KPIs and no control-group divergence.
   - *Power / weather / HVAC / GNSS / core*: their alarm and KPI signatures.
   Each check yields pass / fail / unknown with evidence_ids. Pass the scorecard to the ranker as structured input and show it in
   the report ("why this cause, why not the others"). Write the rules from domain knowledge (taxonomy descriptions, telecom skill),
   not from the answer key.
2. **Ranker robustness:** set a higher reasoning effort for the ranker only (configurable; supported on gpt-5 deployments), and add
   **self-consistency**: run the ranker k times (default 3, configurable) and take the majority L3, weighting by discriminator
   agreement. Report the agreement in the trace. Keep cost visible.
3. **Red-herring coverage:** the supervisor **always** dispatches power_weather_agent when there are active weather alerts or power
   alarms at as_of, and event_context_agent when an event is in progress (cheap deterministic pre-check). The ranker must output
   an explicit "dismissed alternatives" list covering every active external factor, with evidence.
4. **Speed:** parallelism check, tighter specialist tool budgets where safe, caching of repeated tool calls within a run. Target
   p50 ≤ 90 s per run (report it; don't sacrifice correctness).

### Part 3 – Tests
- Unit: the anti-cheating scan; discriminator checks on fixture evidence (each L3 has a pass case and a fail case); majority-vote
  logic; the supervisor's red-herring dispatch rule; the action-question parsing; usage instrumentation.
- Strengthen `test_hero_rca_integration.py`: assert the dismissed alternatives include weather/storm, the mains failure on the
  unaffected site, and capacity/PRB; assert the evidence includes the pre-change no-loss baseline (utilisation_history).

### Targets (report against them)
- Hero RS-01: correct L3 + action in **3/3** runs; red herrings dismissed in 3/3.
- Overall: ≥ 6 of 7 scenarios correct by majority vote; **0** forbidden actions recommended in any run; citation integrity 100%.
- p50 latency and average cost per run reported.

### Finish
Update `docs/02_architecture.md` (discriminators + self-consistency), `docs/03_milestones.md` (M5 ✅, M6 ⏳) and `backend/README.md`
(`just eval`). `just lint` / `typecheck` / `test` / `test-integration` green; `just eval --runs 3` executed and the report committed.
Propose the commit `feat(agents): M5-B eval harness, discriminators, self-consistency` and wait. Do not push. Reply with the checkpoint
format including the eval summary table (per scenario: L3 correct x/3, action correct x/3, forbidden 0/3, red herrings, p50 latency,
cost) and **stop**.
