"""As_of-safe, read-only agent tools (evidence retrieval).

Where this sits in the flow:
    nih.data -> [nih.tools] -> nih.agents (LangGraph domain-agent nodes).

What it does:
    Will expose typed, read-only functions (RAN, transport, change, power/weather,
    event context, core) that each domain agent calls to gather evidence. Every
    tool takes an `as_of` parameter and returns evidence with `source_table`,
    `query_id`, and `time_window` so the UI can cite it.

Key domain notes:
    - Tools must never read qih_telecom_synthetic_v1/eval/.
    - Implemented starting in M3 (data access layer + as_of-safe agent tools).
"""
