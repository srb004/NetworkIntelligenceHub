# Claude Code prompt – Milestone M5 Part A: the LangGraph multi-agent RCA team

> M5 is split into two gated parts:
> **M5-A (this prompt)** – build the agent graph, guardrails, live trace, and a CLI runner, then prove the hero case end to end.
> **M5-B (next)** – the evaluation harness over RS-01..RS-07, scoring, prompt tuning, latency/cost table.
>
> Prerequisite: M4 committed (`be5a287`). LLM = Azure OpenAI chat deployment `gpt-5-mini` via `nih.llm.factory.get_chat_model()`.
> Start Claude Code in `Desktop\Verizon_POC` in **plan mode** and paste everything below the line.

---

We are starting **Milestone M5 – Part A** (Construct stage): the AI agent team that performs root-cause analysis.

**Read first:** `CLAUDE.md`, `docs/02_architecture.md` (agent design section), `docs/03_milestones.md` (M5),
`docs/04_demo_storyline.md`, `docs/tools_catalog.md`, `backend/src/nih/tools/{registry,evidence,asof,actions,detect,knowledge}.py`,
`backend/src/nih/llm/factory.py`, `qih_telecom_synthetic_v1/reference/taxonomy.csv` (note the `routed_to_agent` column),
and the skills `coding-standards`, `verizon-rca-project-context` and `telecom-network-analytics`.
Show me a plan (state model, graph diagram, node list, prompts, tests) and **wait for approval**.

### Principles (non-negotiable)
1. **The LLM reasons and writes; it never invents numbers.** Every factual claim must cite `evidence_id`s that exist in
   the run's evidence store. A validator drops or flags uncited claims, and the report lists only cited facts.
2. **Time safety cannot be bypassed.** The investigation's `as_of` is bound into every tool call by a wrapper. Tool schemas
   exposed to the LLM **do not include `as_of`**; the LLM cannot pass or change it. Test this.
3. **Safety decisions are deterministic.** Action eligibility comes from `tools/actions.py` (`rank_actions`/`check_action`).
   The LLM may only choose among eligible actions and explain them; it can never mark an ineligible action as recommended.
4. **Agents never see the answer key.** No `eval/` or `nih_eval` access anywhere in `src/`.
5. **Readable code.** One file per node, with a header docstring stating its role, inputs read from state, outputs written,
   allowed tools, and what it must NOT do. Prompts live in `backend/src/nih/agents/prompts/*.md` with a purpose header and version.

### Graph – `backend/src/nih/agents/` (LangGraph 1.x, StateGraph)
```
state.py            InvestigationState (pydantic/TypedDict): request{question, as_of, incident?}, triage, assignments,
                    evidence{evidence_id -> Evidence}, findings[], hypotheses[], action_assessments[], report, trace[], errors[]
tooling.py          bind_tools_for(agent_name, as_of) -> LangChain tools from registry, as_of injected, per-agent allow-list,
                    per-call logging + trace events, call budget (MAX_TOOL_CALLS_PER_AGENT, e.g. 6)
graph.py            build_graph() and the public API: run_investigation(...) / stream_investigation(...)
nodes/
  supervisor.py       triage: if no incident given, call detect_anomalies/group_incidents at as_of; classify candidate L1 domains
                      with the taxonomy; choose specialists to dispatch (always include knowledge + event_context for venue/ring incidents)
  ran_agent.py        tools: site/cell KPIs, baseline, neighbours, active alarms (radio)
  transport_agent.py  tools: CSR transport, compare_rings, utilisation_history, ring members, active alarms (transport)
  change_agent.py     tools: recent changes, sw_footprint, sw_state, query templates Q01/Q02/Q15
  power_weather_agent.py  tools: power status, weather alerts, site context
  event_context_agent.py  tools: events (venue-proximate sites), tickets, care contacts
  core_agent.py       tools: core alarms, alarm storm summary, market-wide incident info
  knowledge_agent.py  tools: search_knowledge, get_document (queries built from the other agents' symptoms, when available)
  hypothesis_ranker.py  ("evidence judge") structured output: ranked hypotheses, each with taxonomy L1/L2/L3, root-cause object,
                      confidence (0–1), supporting and contradicting evidence_ids, and explicitly dismissed alternatives/red herrings with reasons
  action_arbiter.py   deterministic: rank_actions(top hypothesis L3, targets, as_of) + check_action for any action proposed in tickets
                      or runbooks (e.g. steering); LLM writes only the rationale text
  report_writer.py    RCAReport (pydantic) + markdown: summary, root cause + confidence, propagation/timeline, evidence table
                      (citations), red herrings dismissed, recommended action + approval required + rejected actions with failed checks, impact
prompts/            supervisor.md, specialist_base.md (+ short per-agent addenda), hypothesis_ranker.md, report_writer.md
```
- Specialists run **in parallel** (LangGraph `Send` fan-out), each as a small tool-calling loop with its own allow-list and budget,
  returning structured `Finding`s (claim, evidence_ids, direction supports/contradicts, which hypothesis it bears on).
- Use `with_structured_output` for supervisor, specialist findings, ranker and report. Do **not** set `temperature` (gpt-5
  family deployments may reject it); put model parameters in config.
- **Trace:** every node and tool call emits a `TraceEvent` (ts, node, kind: started | tool_call | tool_result | finding |
  decision | completed | error, short human-readable message, evidence_ids). Expose them via LangGraph streaming
  (custom stream mode) so M6 can forward them over SSE unchanged.
- Timeouts and retries on LLM calls. A failed specialist must not crash the run; it records an error event and the ranker
  proceeds with lower confidence.
- LangSmith/LangChain tracing **off** by default (no data leaves except to Azure OpenAI); make it a setting.

### Runner – `scripts/run_rca.py` + `just rca`
`just rca --question "..." --as-of "2026-10-30 19:15"` prints the live trace (one line per event), then the markdown report,
and saves the full result JSON to `data/runs/<timestamp>.json` (gitignored). The runner takes question and as_of as
arguments; it must not read the eval answer key.

### Tests
- Unit (no network; fake chat model, e.g. LangChain's fake/generic chat model with scripted responses, plus DuckDB fixtures):
  graph wiring and fan-out; **the LLM cannot override as_of** (a scripted tool call that tries to pass as_of is rejected or
  ignored, and the tool still receives the bound value); per-agent tool allow-lists enforced; tool budget enforced; citation
  validator drops claims with unknown evidence_ids; the arbiter never recommends an ineligible action even if the LLM asks;
  a specialist exception degrades gracefully; trace events emitted in order.
- Integration (`@pytest.mark.integration`, real Azure OpenAI + DuckDB backend for speed/determinism), hero only for now:
  question "Riverside cluster is degrading during the concert. What is the root cause and what should we do?" at
  `2026-10-30 19:15` →
  - top hypothesis L1 Transport / L2 Router software / L3 "Software defect - QoS/queuing", root-cause object CSR-OS 7.5.0 /
    CHG-1027-014, confidence ≥ 0.6;
  - evidence includes the R3-vs-R4 comparison, the 17-Oct no-loss baseline, CHG-1027-014, the 7.5.0 footprint, and KV-001 KI-7712;
  - recommended action ACT-CSR-RB-01 or ACT-CSR-QOS-01 with approval text; ACT-STEER-01 **not** recommended;
  - red herrings (thunderstorm watch, MKC044 mains failure, high PRB) mentioned as dismissed;
  - every claim in the report cites an existing evidence_id; no evidence timestamp is later than as_of.
  Record latency and token usage for the run.

### Finish
Update `docs/02_architecture.md` (agent section with a Mermaid graph diagram of the actual graph), `docs/03_milestones.md`
(M5-A ✅), and `backend/README.md` (how to run `just rca`). `just lint` / `typecheck` / `test` / `test-integration` green.
Propose the commit `feat(agents): M5-A LangGraph multi-agent RCA team` and wait. Do not push. Reply with the checkpoint format,
including the hero run's trace summary (agents dispatched, tool calls per agent, total time, tokens) and the generated
report's summary, root cause, top 5 evidence items and recommended/rejected actions, then **stop**.
