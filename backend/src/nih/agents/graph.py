"""The RCA `StateGraph`: wiring, and the public `run_investigation`/`stream_investigation` API.

Where this sits in the flow:
    nih.agents.nodes.* -> [this module] -> scripts/run_rca.py (`just rca`) and
    nih.api (M6, streams `TraceEvent`s over SSE).

What it does:
    `build_graph()` wires the supervisor, the deterministic core evidence
    pack, seven specialists (dispatched in parallel via `Send`), the
    hypothesis ranker, the deterministic action arbiter, and the report
    writer into one `StateGraph`. `run_investigation` runs it to completion;
    `stream_investigation` yields `TraceEvent`s live via LangGraph's custom
    stream mode, unchanged for M6 to forward over SSE.

Key domain notes:
    - `core_evidence_pack` always runs between `supervisor` and the
      specialist fan-out (it no-ops immediately for a non-transport/
      non-ring-scoped incident) so the ring-vs-ring control-group evidence
      it gathers is already in `state.evidence` before any specialist's own
      LLM tool-calling loop starts.
    - The fan-out edge (`_fan_out_to_specialists`) returns a `Send` per
      dispatched agent so they run in parallel, each with its own
      `current_agent`-tagged state copy; every specialist still edges into
      `hypothesis_ranker` for the fan-in. When no incident was found (or
      none was dispatched), the same conditional edge sends straight to
      `hypothesis_ranker` with zero findings -- that node (and every node
      after it) is written to degrade gracefully, not crash, on an empty run.
    - LangSmith/LangChain tracing is off by default (`Settings.
      langsmith_tracing_enabled`); `build_graph()` sets the env var once,
      before any LLM call, so "no data leaves except to the configured LLM
      provider" holds without every node needing to check it.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import datetime
from typing import Any

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send

from nih.agents.nodes.action_arbiter import action_arbiter
from nih.agents.nodes.change_agent import change_agent
from nih.agents.nodes.core_agent import core_agent
from nih.agents.nodes.core_evidence_pack import core_evidence_pack
from nih.agents.nodes.event_context_agent import event_context_agent
from nih.agents.nodes.hypothesis_ranker import hypothesis_ranker
from nih.agents.nodes.knowledge_agent import knowledge_agent
from nih.agents.nodes.power_weather_agent import power_weather_agent
from nih.agents.nodes.ran_agent import ran_agent
from nih.agents.nodes.report_writer import report_writer
from nih.agents.nodes.supervisor import supervisor
from nih.agents.nodes.transport_agent import transport_agent
from nih.agents.state import IncidentRef, InvestigationState, RequestContext, TraceEvent
from nih.config.settings import get_settings

_SPECIALIST_NODES = {
    "ran_agent": ran_agent,
    "transport_agent": transport_agent,
    "change_agent": change_agent,
    "power_weather_agent": power_weather_agent,
    "event_context_agent": event_context_agent,
    "core_agent": core_agent,
    "knowledge_agent": knowledge_agent,
}


def _fan_out_to_specialists(state: InvestigationState) -> list[Send]:
    """Turn `state.assignments` into a parallel `Send` per dispatched specialist.

    Falls straight through to `hypothesis_ranker` (with zero findings) when
    nothing was dispatched -- the "no candidate incident" / triage-only path.
    """
    if not state.assignments:
        return [Send("hypothesis_ranker", state)]
    return [
        Send(name, state.model_copy(update={"current_agent": name})) for name in state.assignments
    ]


def build_graph() -> CompiledStateGraph[Any, Any, Any, Any]:
    """Build and compile the RCA `StateGraph`.

    Returns:
        A compiled graph ready for `.invoke()`/`.stream()`.
    """
    settings = get_settings()
    os.environ["LANGCHAIN_TRACING_V2"] = "true" if settings.langsmith_tracing_enabled else "false"

    graph = StateGraph(InvestigationState)
    graph.add_node("supervisor", supervisor)
    graph.add_node("core_evidence_pack", core_evidence_pack)
    for name, fn in _SPECIALIST_NODES.items():
        graph.add_node(name, fn)
    graph.add_node("hypothesis_ranker", hypothesis_ranker)
    graph.add_node("action_arbiter", action_arbiter)
    graph.add_node("report_writer", report_writer)

    graph.add_edge(START, "supervisor")
    graph.add_edge("supervisor", "core_evidence_pack")
    graph.add_conditional_edges(
        "core_evidence_pack",
        _fan_out_to_specialists,
        path_map=[*_SPECIALIST_NODES, "hypothesis_ranker"],
    )
    for name in _SPECIALIST_NODES:
        graph.add_edge(name, "hypothesis_ranker")
    graph.add_edge("hypothesis_ranker", "action_arbiter")
    graph.add_edge("action_arbiter", "report_writer")
    graph.add_edge("report_writer", END)

    return graph.compile()


def _initial_state(
    question: str, as_of: datetime, incident: IncidentRef | None
) -> InvestigationState:
    """Build the investigation's initial state from the runner's inputs."""
    request = RequestContext(question=question, as_of=as_of, incident=incident)
    return InvestigationState(request=request)


def run_investigation(
    question: str, as_of: datetime, incident: IncidentRef | None = None
) -> InvestigationState:
    """Run one RCA investigation to completion.

    Args:
        question: The free-text question being investigated.
        as_of: The replay clock; no tool ever reads data after this instant.
        incident: A pre-scoped incident, if already known. `None` means the
            supervisor must detect one itself.

    Returns:
        The final `InvestigationState`, including `report`.
    """
    graph = build_graph()
    result = graph.invoke(_initial_state(question, as_of, incident))
    return InvestigationState.model_validate(result)


def stream_investigation(
    question: str, as_of: datetime, incident: IncidentRef | None = None
) -> Iterator[TraceEvent]:
    """Run one RCA investigation, yielding `TraceEvent`s live as the graph executes.

    Args:
        question: The free-text question being investigated.
        as_of: The replay clock; no tool ever reads data after this instant.
        incident: A pre-scoped incident, if already known. `None` means the
            supervisor must detect one itself.

    Yields:
        Every `TraceEvent` emitted by `nih.agents.trace.append_trace`, in
        the order each node/tool call produced it.
    """
    graph = build_graph()
    for chunk in graph.stream(_initial_state(question, as_of, incident), stream_mode="custom"):
        yield TraceEvent.model_validate(chunk)
