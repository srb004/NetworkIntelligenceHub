"""As_of-safe, read-only agent tools (evidence retrieval).

Where this sits in the flow:
    nih.data -> [nih.tools] -> nih.agents (LangGraph domain-agent nodes).

What it does:
    Exposes typed, read-only functions (network, transport, alarms, changes,
    topology, context, impact) that each domain agent calls to gather
    evidence. Every tool takes an `as_of` parameter and returns a
    `ToolResult` of `Evidence` (source tables, row counts, a cited summary)
    so the UI can show why, not just a conclusion. `nih.tools.registry` lists
    every tool for M5's LangGraph/LangChain binding.

Key domain notes:
    - `nih.tools.asof` is the single leakage-safety module every domain tool
      imports; no tool re-implements an as_of visibility rule locally.
    - Tools never read qih_telecom_synthetic_v1/eval/ or nih_eval.
"""
