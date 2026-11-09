"""LangGraph node functions for the RCA graph: one file per node.

Where this sits in the flow:
    nih.agents.tooling / nih.agents.state -> [this package: supervisor,
    seven specialists, hypothesis_ranker, action_arbiter, report_writer] ->
    nih.agents.graph (wires them into a `StateGraph`).

What it does:
    Each module exports exactly one public node function, matching its
    filename, with a header docstring stating its role, what it reads/writes
    on `InvestigationState`, its allowed tools, and what it must NOT do.
    `_specialist_base.py` is not a node itself -- it's the shared two-phase
    tool-calling engine every specialist node delegates to.
"""

from __future__ import annotations
