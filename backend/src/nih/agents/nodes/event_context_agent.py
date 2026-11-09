"""Event-context specialist node: venue-proximate events and customer-care signal.

Where this sits in the flow:
    nih.agents.graph (dispatched via `Send` from supervisor) -> [this node]
    -> nih.agents.nodes.hypothesis_ranker (fan-in).

Role:
    Check for an expected-load explanation (a concert/game near the affected
    sites) and gather independent customer-impact evidence (care contacts)
    -- always dispatched for venue/ring-scoped incidents per the supervisor's
    routing rule.

Reads from state:
    `request` (question, as_of).

Writes to state:
    `evidence` (new items from this turn's tool calls), `findings`, `trace`,
    and `errors` (only if the turn fails).

Allowed tools:
    `nih.agents.tooling.AGENT_TOOL_ALLOWLIST["event_context_agent"]` --
    venue-proximate events, customer-care contact counts.

Must NOT:
    Decide the root cause, recommend or reject any action, or exceed its
    tool-call budget -- `nih.agents.tooling.bind_tools_for` enforces the
    budget; this node only runs the loop and degrades gracefully on error.
"""

from __future__ import annotations

from datetime import datetime

from nih.agents.nodes._specialist_base import run_specialist
from nih.agents.state import AgentError, InvestigationState, TraceEvent

AGENT_NAME = "event_context_agent"


def event_context_agent(state: InvestigationState) -> dict[str, object]:
    """Run the event-context specialist's tool-calling turn.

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
