"""RAN specialist node: cell/site KPIs, neighbours, radio alarms.

Where this sits in the flow:
    nih.agents.graph (dispatched via `Send` from supervisor) -> [this node]
    -> nih.agents.nodes.hypothesis_ranker (fan-in).

Role:
    Investigate RAN-domain symptoms for the incident under study (radio unit
    faults, sleeping cells, GNSS/sync loss, unplanned congestion, and
    ACT-STEER-01 headroom when steering looks plausible).

Reads from state:
    `request` (question, as_of).

Writes to state:
    `evidence` (new items from this turn's tool calls), `findings`, `trace`,
    and `errors` (only if the turn fails).

Allowed tools:
    `nih.agents.tooling.AGENT_TOOL_ALLOWLIST["ran_agent"]` -- site/cell KPIs,
    baseline comparison, neighbour headroom, active alarms, site context,
    ring membership.

Must NOT:
    Decide the root cause, recommend or reject any action, or exceed its
    tool-call budget -- `nih.agents.tooling.bind_tools_for` enforces the
    budget; this node only runs the loop and degrades gracefully on error.
"""

from __future__ import annotations

from datetime import datetime

from nih.agents.nodes._specialist_base import run_specialist
from nih.agents.state import AgentError, InvestigationState, TraceEvent

AGENT_NAME = "ran_agent"


def ran_agent(state: InvestigationState) -> dict[str, object]:
    """Run the RAN specialist's tool-calling turn.

    Args:
        state: The current `InvestigationState`.

    Returns:
        A partial-state update dict (`evidence`, `findings`, `trace`, and
        `errors` on failure) for LangGraph to merge via each field's reducer.
    """
    try:
        return run_specialist(AGENT_NAME, f"{AGENT_NAME}.md", state)
    except Exception as exc:
        return {
            "errors": [AgentError(node=AGENT_NAME, message=str(exc), ts=datetime.now())],
            "trace": [
                TraceEvent(ts=datetime.now(), node=AGENT_NAME, kind="error", message=str(exc))
            ],
            "findings": [],
        }
