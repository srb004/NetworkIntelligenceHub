"""Tests for nih.agents.graph: graph compilation and `Send`-based fan-out.

No network/LLM calls -- `_fan_out_to_specialists` is pure state -> `Send`
routing logic, and `build_graph()` only wires node functions together.
"""

from __future__ import annotations

from datetime import datetime

from nih.agents.graph import _fan_out_to_specialists, build_graph
from nih.agents.state import SPECIALIST_AGENT_NAMES, InvestigationState, RequestContext

AS_OF = datetime(2026, 10, 30, 19, 15)


def test_build_graph_has_exactly_the_expected_nodes() -> None:
    graph = build_graph()
    nodes = set(graph.get_graph().nodes) - {"__start__", "__end__"}
    expected = {
        "supervisor",
        "core_evidence_pack",
        *SPECIALIST_AGENT_NAMES,
        "hypothesis_ranker",
        "action_arbiter",
        "report_writer",
    }
    assert nodes == expected


def test_fan_out_sends_one_per_assignment_with_current_agent_set() -> None:
    state = InvestigationState(
        request=RequestContext(question="q", as_of=AS_OF),
        assignments=["transport_agent", "knowledge_agent"],
    )

    sends = _fan_out_to_specialists(state)

    assert {s.node for s in sends} == {"transport_agent", "knowledge_agent"}
    for send in sends:
        assert isinstance(send.arg, InvestigationState)
        assert send.arg.current_agent == send.node


def test_fan_out_with_no_assignments_routes_straight_to_hypothesis_ranker() -> None:
    state = InvestigationState(request=RequestContext(question="q", as_of=AS_OF), assignments=[])

    sends = _fan_out_to_specialists(state)

    assert len(sends) == 1
    assert sends[0].node == "hypothesis_ranker"
