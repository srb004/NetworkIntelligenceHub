"""LangGraph multi-agent root-cause-analysis (RCA) graph.

Where this sits in the flow:
    nih.tools + nih.rag -> [nih.agents: triage/supervisor, domain agents,
    hypothesis_ranker, action_arbiter, report_writer] -> nih.api (streamed trace).

What it does:
    Will hold the supervisor/triage node that classifies an incident and
    dispatches domain agents (ran_agent, transport_agent, change_agent,
    power_weather_agent, event_context_agent, core_agent), the knowledge_agent
    (RAG), the hypothesis_ranker, the deterministic action_arbiter, and the
    report_writer, wired together as a LangGraph graph over shared state
    (incident, as_of, evidence[], hypotheses[], trace[]).

Key domain notes:
    - The action_arbiter must check nih.config/action_catalog preconditions in
      code, not rely on the LLM alone (see docs/02_architecture.md).
    - Implemented starting in M5 (LangGraph multi-agent RCA + eval harness).
"""
