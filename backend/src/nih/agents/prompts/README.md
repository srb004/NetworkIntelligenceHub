# agents/prompts/

Versioned agent prompt files (`*.md`), one per agent node, each with a header comment stating
its purpose and version (M5-A).

- `supervisor.md` -- triage/dispatch classification.
- `specialist_base.md` -- shared preamble, prepended to every specialist's own addendum
  (`ran_agent.md`, `transport_agent.md`, `change_agent.md`, `power_weather_agent.md`,
  `event_context_agent.md`, `core_agent.md`, `knowledge_agent.md`).
- `hypothesis_ranker.md` -- the evidence judge that ranks root-cause hypotheses.
- `report_writer.md` -- the final report's narrative-only sections.
