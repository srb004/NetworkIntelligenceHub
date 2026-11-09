"""LangGraph multi-agent root-cause-analysis (RCA) graph.

Where this sits in the flow:
    nih.tools + nih.rag -> [nih.agents: triage/supervisor, domain agents,
    hypothesis_ranker, action_arbiter, report_writer] -> nih.api (streamed trace).

What it does:
    A supervisor/triage node classifies an incident and dispatches domain
    agents (ran_agent, transport_agent, change_agent, power_weather_agent,
    event_context_agent, core_agent) plus the knowledge_agent (RAG) in
    parallel. Their cited findings feed the hypothesis_ranker, then the
    deterministic action_arbiter, then the report_writer -- wired together as
    a LangGraph `StateGraph` over shared state (`nih.agents.state.
    InvestigationState`: request, triage, assignments, evidence, findings,
    hypotheses, action_assessments, report, trace, errors).

Key domain notes:
    - The action_arbiter checks nih.tools.actions (action_catalog)
      preconditions in code, not via the LLM alone (see
      docs/02_architecture.md).
    - `as_of` is bound into every specialist's tools by
      `nih.agents.tooling.bind_tools_for`; the LLM-facing tool schema never
      includes it (nih.agents.tooling._strip_as_of), so it cannot be seen or
      overridden by any agent.
    - Public API: `build_graph`, `run_investigation`, `stream_investigation`
      (see `nih.agents.graph`).
"""

from __future__ import annotations

from nih.agents.graph import build_graph, run_investigation, stream_investigation

__all__ = ["build_graph", "run_investigation", "stream_investigation"]
