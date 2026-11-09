# Claude Code prompt – M5-B LITE (budget mode): hero stability + quick eval

> Replaces the full M5-B prompt (kept for later). Budget rules: no plan mode, no re-asking, one checkpoint at the end, concise output.

---

Milestone **M5-B lite**. Usage budget is tight: work efficiently, keep explanations short, avoid long verification loops,
and do not re-read files you have already read in this session. Context: `CLAUDE.md`, `backend/src/nih/agents/**`.

Do exactly these 5 things, then stop:

1. **Red-herring dispatch:** in the supervisor, deterministically **always** dispatch `power_weather_agent` when weather alerts or
   power alarms are active at as_of, and `event_context_agent` when an event is in progress. The ranker prompt must list every active
   external factor under "dismissed alternatives" with evidence.
2. **Discriminator scorecard** (`agents/discriminators.py`, small and deterministic): from the evidence store, compute pass/fail/unknown
   for 4 generic checks and pass them to the ranker as structured input:
   (a) affected CSRs all share one software build, (b) a peer group at comparable utilisation is clean (control group),
   (c) the onset follows a change on the affected elements, (d) the same elements had no loss at similar load before that change.
   General rules only; no site, ring, build or ID literals in agent code or prompts.
3. **Self-consistency:** run the ranker 3× (config `RANKER_VOTES=3`) and take the majority L3; record the agreement in the trace.
4. **Token/latency usage** recorded in the run result (LangChain usage metadata).
5. **Quick eval** `tests/eval/run_eval.py` + `just eval` (the only code that may read `qih_telecom_synthetic_v1/eval/`): run RS-01 **3×**
   and RS-02..RS-07 **1× each** on DuckDB. Score L3 correct, action correct, forbidden action recommended (must be 0), red herrings
   dismissed, latency, tokens. Write `docs/eval/eval_report.md`.

Tests: unit tests for 1–3 only (fake model). Run `just lint`, `just typecheck`, `just test` once at the end. Commit
`feat(agents): M5-B lite stability + quick eval` (no push) **without asking**, then reply with only: the eval table, p50 latency, tokens per run,
and any scenario that failed with a one-line reason. Stop.
