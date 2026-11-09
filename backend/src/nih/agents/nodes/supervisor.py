"""Supervisor/triage node: classify the candidate incident and dispatch specialists.

Where this sits in the flow:
    nih.agents.graph (START) -> [this node] -> a `Send`-based fan-out edge ->
    the dispatched specialist nodes (or straight to hypothesis_ranker if no
    incident is found).

Role:
    If no incident was given, find one deterministically
    (`nih.tools.detect.detect_anomalies`/`group_incidents` -- never an LLM
    tool call, since `group_incidents` needs a `list[Anomaly]` an LLM
    couldn't usefully reconstruct). Classify it against `taxonomy.csv` via
    one structured-output call, then deterministically correct and widen the
    LLM's proposed dispatch list before it becomes `state.assignments`.

Reads from state:
    `request` (question, as_of, optional `incident`).

Writes to state:
    `request` (with `incident` filled in, if it had to be detected), `triage`,
    `assignments`, `trace`.

Allowed tools:
    None via LLM tool-calling -- `detect_anomalies`/`group_incidents` are
    called directly in Python, and the taxonomy table is loaded directly via
    `nih.data`, not exposed as an LLM tool.

Must NOT:
    Let the LLM's proposed `agents_to_dispatch` go un-corrected: the mapped
    `routed_to_agent` for the chosen `l3_failure_mode_guess` is always forced
    in, `knowledge_agent`/`event_context_agent` are always forced in for any
    real incident, and every name is validated against the fixed specialist
    set before becoming `state.assignments`.
"""

from __future__ import annotations

import logging
from datetime import datetime

from nih.agents.state import (
    SPECIALIST_AGENT_NAMES,
    DispatchDecision,
    IncidentRef,
    InvestigationState,
    TraceEvent,
)
from nih.agents.taxonomy import load_taxonomy, taxonomy_markdown
from nih.agents.trace import append_trace
from nih.llm.factory import get_chat_model
from nih.tools.detect import CandidateIncident, detect_anomalies, group_incidents

logger = logging.getLogger(__name__)

# Per docs/02_architecture.md: knowledge + event context are always useful
# evidence for a venue/ring-scoped (or market-scoped) real incident, so they
# are forced into the dispatch set regardless of what the LLM proposed.
_ALWAYS_INCLUDE_FOR_REAL_INCIDENT = ("knowledge_agent", "event_context_agent")

# detect_anomalies' raw signal name -> the specialist(s) whose tools can
# actually explain it. This is the deterministic safety net behind dispatch:
# the LLM's taxonomy guess alone can mis-classify a transport-caused ring
# incident as e.g. "expected event load" before any specialist has gathered
# real evidence (a plausible but wrong first guess) -- but the raw anomaly
# signal that triggered detection is already known facts, not a guess, so
# every agent it implicates is forced into the dispatch set regardless of
# what l3_failure_mode_guess the LLM picked.
_SIGNAL_TO_AGENTS: dict[str, tuple[str, ...]] = {
    "sess_drop_rate_pct": ("ran_agent",),
    "ho_sr_pct": ("ran_agent",),
    "rrc_setup_sr_pct": ("ran_agent",),
    "cell_avail_pct": ("ran_agent",),
    "high_prb": ("ran_agent",),
    "thp_degradation_pct": ("ran_agent", "power_weather_agent"),
    "sleeping_cell_volume_ratio": ("ran_agent",),
    "ul_noise_rise_db": ("ran_agent",),
    "traffic_drop_with_alarm": ("ran_agent", "power_weather_agent"),
    "loss_pct": ("transport_agent", "change_agent"),
    "out_queue_drops": ("transport_agent",),
    "in_crc_errors": ("transport_agent",),
    "link_down": ("transport_agent",),
}


def _pick_incident(incidents: list[CandidateIncident]) -> IncidentRef | None:
    """Pick the most severe candidate incident (critical over warning), if any."""
    if not incidents:
        return None
    top = min(incidents, key=lambda i: i.severity != "critical")
    return IncidentRef(
        incident_id=top.incident_id,
        ring_id=top.ring_id,
        site_ids=top.site_ids,
        scope=top.scope,
        top_symptoms=top.top_symptoms,
    )


def _correct_dispatch(
    decision: DispatchDecision, l3_to_agent: dict[str, str], incident: IncidentRef
) -> list[str]:
    """Deterministically correct the LLM's proposed dispatch list.

    Step 1: keep only proposed names that are real specialist nodes.
    Step 2: force in the agent the taxonomy maps the chosen L3 to, if it's
        missing from the LLM's list.
    Step 3: force in every agent `_SIGNAL_TO_AGENTS` maps the incident's own
        `top_symptoms` to -- these are raw detected signals, not a guess, so
        they override a mistaken "it's just the event" classification.
    Step 4: always force in knowledge_agent + event_context_agent -- this
        function is only called once a real incident exists.

    Args:
        decision: The supervisor's structured-output classification.
        l3_to_agent: `l3_failure_mode` -> `routed_to_agent`, from the
            taxonomy table.
        incident: The candidate incident being classified.

    Returns:
        A sorted, deduplicated, validated list of specialist node names.
    """
    dispatch = {a for a in decision.agents_to_dispatch if a in SPECIALIST_AGENT_NAMES}
    mapped_agent = l3_to_agent.get(decision.l3_failure_mode_guess or "")
    if mapped_agent and mapped_agent in SPECIALIST_AGENT_NAMES:
        dispatch.add(mapped_agent)
    for symptom in incident.top_symptoms:
        dispatch.update(_SIGNAL_TO_AGENTS.get(symptom, ()))
    dispatch.update(_ALWAYS_INCLUDE_FOR_REAL_INCIDENT)
    return sorted(dispatch)


def supervisor(state: InvestigationState) -> dict[str, object]:
    """Classify the incident (detecting one if none given) and dispatch specialists.

    Args:
        state: The current `InvestigationState`.

    Returns:
        A partial-state update: `request` (incident filled in if detected),
        `triage`, `assignments`, `trace`.
    """
    as_of = state.request.as_of
    trace: list[TraceEvent] = []
    append_trace(
        trace, TraceEvent(ts=datetime.now(), node="supervisor", kind="started", message="triage")
    )

    incident = state.request.incident
    if incident is None:
        anomalies = detect_anomalies(as_of)
        incidents, _informational = group_incidents(anomalies, as_of)
        incident = _pick_incident(incidents)
        detect_message = (
            f"detect_anomalies/group_incidents -> {len(incidents)} candidate incident(s)"
        )
        append_trace(
            trace,
            TraceEvent(
                ts=datetime.now(), node="supervisor", kind="decision", message=detect_message
            ),
        )

    request = state.request.model_copy(update={"incident": incident})

    if incident is None:
        append_trace(
            trace,
            TraceEvent(
                ts=datetime.now(),
                node="supervisor",
                kind="completed",
                message="no candidate incident found; no specialists dispatched",
            ),
        )
        return {
            "request": request,
            "triage": DispatchDecision(
                agents_to_dispatch=[], reasoning="no candidate incident detected at this as_of"
            ),
            "assignments": [],
            "trace": trace,
        }

    taxonomy = load_taxonomy()
    l3_to_agent = dict(zip(taxonomy["l3_failure_mode"], taxonomy["routed_to_agent"], strict=True))

    model = get_chat_model().with_structured_output(DispatchDecision)
    prompt = (
        "You are the RCA supervisor. Classify the candidate incident below against "
        "this taxonomy and propose which specialist agents to dispatch. Pick "
        "`l3_failure_mode_guess` only from the taxonomy table given -- never invent "
        "a row.\n\n"
        f"Question: {state.request.question}\n"
        f"Candidate incident: ring={incident.ring_id}, sites={incident.site_ids}, "
        f"scope={incident.scope}, detected symptoms={incident.top_symptoms}\n\n"
        f"Taxonomy:\n{taxonomy_markdown(taxonomy)}\n\n"
        f"Valid agent names: {sorted(SPECIALIST_AGENT_NAMES)}"
    )
    decision = model.invoke(prompt)
    assert isinstance(decision, DispatchDecision)

    final_assignments = _correct_dispatch(decision, l3_to_agent, incident)
    append_trace(
        trace,
        TraceEvent(
            ts=datetime.now(),
            node="supervisor",
            kind="decision",
            message=f"dispatching to {final_assignments}",
        ),
    )

    return {
        "request": request,
        "triage": decision,
        "assignments": final_assignments,
        "trace": trace,
    }
