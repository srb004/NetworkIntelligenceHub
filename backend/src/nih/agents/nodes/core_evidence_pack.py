"""Deterministic core evidence pack: the control-group proof, gathered without an LLM.

Where this sits in the flow:
    nih.agents.nodes.supervisor -> [this node] -> the `Send`-fanned specialist
    nodes (nih.agents.graph).

Role:
    When the supervisor's triage already points at transport/ring-scoped
    degradation (`transport_agent` is in `state.assignments` and the incident
    has a `ring_id`), deterministically gather the evidence that most
    reliably proves or disproves a router/software-specific cause -- a
    ring-vs-ring control-group comparison, the affected CSRs' software
    state, recent changes on the ring, and a real comparable-load
    utilisation baseline -- before the LLM specialists start their own
    (budgeted, LLM-chosen) tool calls. No-op otherwise.

Reads from state:
    `request` (incident, as_of), `assignments`.

Writes to state:
    `evidence`, `trace`.

Allowed tools:
    `get_recent_changes`, `get_ring_members`, `get_sw_state`,
    `get_sw_footprint`, `compare_rings` (peer ring picked by
    `_most_similar_utilisation_ring`), `get_csr_transport`,
    `utilisation_history` (window picked by `_find_comparable_load_window`),
    `search_knowledge` -- called directly in Python, never via LLM
    tool-calling (this node never binds an LLM, so it is not budget-capped
    and never appears in `nih.agents.tooling.AGENT_TOOL_ALLOWLIST`).

Must NOT:
    Call an LLM, or run at all for a non-transport/non-ring-scoped incident
    -- specialists still independently gather whatever evidence their own
    allow-list and prompt call for, unaffected by this node's output beyond
    seeing the extra evidence already in `state.evidence`.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime

from nih.agents.state import InvestigationState, TraceEvent
from nih.agents.timeline import conclusion_from_evidence
from nih.agents.trace import append_trace
from nih.tools.changes import get_recent_changes, get_sw_footprint, get_sw_state
from nih.tools.evidence import Evidence, ToolResult
from nih.tools.knowledge import search_knowledge
from nih.tools.topology import get_ring_members
from nih.tools.transport import (
    _find_comparable_load_window,
    _most_similar_utilisation_ring,
    compare_rings,
    get_csr_transport,
    utilisation_history,
)

NODE_NAME = "core_evidence_pack"

# detect_anomalies' raw signal names, in plain English -- `search_knowledge`'s
# retriever is a BM25+embedding hybrid over natural prose (the knowledge
# vault's own wording), so a query built from raw column names like
# "loss_pct sess_drop_rate_pct" scores far worse than the same symptoms
# described in words. Falls back to the raw name for any symptom not listed
# here (never raises -- a missing mapping just means a slightly weaker query).
_SYMPTOM_PHRASES: dict[str, str] = {
    "loss_pct": "packet loss",
    "out_queue_drops": "queue drops",
    "in_crc_errors": "CRC errors",
    "link_down": "link down",
    "sess_drop_rate_pct": "session drop rate",
    "ho_sr_pct": "handover success rate",
    "rrc_setup_sr_pct": "RRC setup success rate",
    "cell_avail_pct": "cell availability",
    "high_prb": "high PRB utilisation",
    "thp_degradation_pct": "throughput degradation",
    "sleeping_cell_volume_ratio": "near-zero traffic",
    "ul_noise_rise_db": "uplink noise rise",
    "traffic_drop_with_alarm": "traffic drop with an active alarm",
}


def _symptom_phrase(symptom: str) -> str:
    return _SYMPTOM_PHRASES.get(symptom, symptom)


def _run(
    trace: list[TraceEvent],
    evidence: dict[str, Evidence],
    tool_name: str,
    args_desc: str,
    call: Callable[[], ToolResult],
) -> ToolResult:
    """Run one deterministic tool call, tracing it the same shape a specialist's would be.

    Args:
        trace: This node's local trace-event list (mutated in place).
        evidence: This node's local evidence accumulator (mutated in place).
        tool_name: The underlying `nih.tools` function's name, for the trace.
        args_desc: A short, human-readable description of the call's args.
        call: Zero-arg thunk that makes the actual tool call.

    Returns:
        The tool's `ToolResult`.
    """
    append_trace(
        trace,
        TraceEvent(
            ts=datetime.now(), node=NODE_NAME, kind="tool_call", message=f"{tool_name}({args_desc})"
        ),
    )
    result = call()
    for ev in result.evidence:
        evidence[ev.evidence_id] = ev
    evidence_ids = [ev.evidence_id for ev in result.evidence]
    append_trace(
        trace,
        TraceEvent(
            ts=datetime.now(),
            node=NODE_NAME,
            kind="tool_result",
            message=f"{tool_name} -> {len(evidence_ids)} evidence item(s)",
            evidence_ids=evidence_ids,
            conclusion=conclusion_from_evidence(result.evidence),
        ),
    )
    return result


def core_evidence_pack(state: InvestigationState) -> dict[str, object]:
    """Deterministically gather the ring-vs-ring control-group evidence pack.

    Step 1: no-op (return `{}`) unless `transport_agent` is dispatched and
        the incident has a `ring_id` -- the supervisor already made that
        triage call; this node never re-derives it.
    Step 2: `get_recent_changes` on the affected ring (7d lookback).
    Step 3: resolve the affected CSR node ids via `get_ring_members`.
    Step 4: `get_sw_state` for those CSRs' current build + change_id.
    Step 5: `get_sw_footprint` for the build found, for blast radius.
    Step 6: `compare_rings` against the most-similar-utilisation peer ring.
    Step 7: `get_csr_transport` for the affected CSRs' current peak load.
    Step 8: a real comparable-load `utilisation_history` baseline, searched
        before the most recent software change found in step 4 -- or an
        explicit "none found" decision event if no such history exists.
    Step 9: `search_knowledge` from the incident's symptoms + build.

    Args:
        state: The current `InvestigationState`.

    Returns:
        A partial-state update: `evidence`, `trace`.
    """
    incident = state.request.incident
    if incident is None or incident.ring_id is None or "transport_agent" not in state.assignments:
        return {}

    trace: list[TraceEvent] = []
    evidence: dict[str, Evidence] = {}
    as_of = state.request.as_of
    ring_id = incident.ring_id
    append_trace(
        trace,
        TraceEvent(
            ts=datetime.now(),
            node=NODE_NAME,
            kind="started",
            message=f"gathering deterministic control-group evidence for ring {ring_id}",
        ),
    )

    _run(
        trace,
        evidence,
        "get_recent_changes",
        f"ring_ids=[{ring_id}]",
        lambda: get_recent_changes(as_of=as_of, ring_ids=[ring_id]),
    )

    members = _run(
        trace, evidence, "get_ring_members", ring_id, lambda: get_ring_members(ring_id, as_of)
    )
    affected_csrs = sorted(
        {str(row["csr_id"]) for ev in members.evidence for row in ev.rows if row.get("csr_id")}
    )
    if not affected_csrs:
        append_trace(
            trace,
            TraceEvent(
                ts=datetime.now(),
                node=NODE_NAME,
                kind="completed",
                message="no CSRs resolved for this ring; stopping the core evidence pack early",
            ),
        )
        return {"evidence": evidence, "trace": trace}

    sw_state = _run(
        trace,
        evidence,
        "get_sw_state",
        ",".join(affected_csrs),
        lambda: get_sw_state(node_ids=affected_csrs, as_of=as_of),
    )
    sw_rows = [row for ev in sw_state.evidence for row in ev.rows]
    builds = sorted({row["sw_build"] for row in sw_rows if row.get("sw_build")})
    if builds:
        build = builds[0]
        _run(
            trace,
            evidence,
            "get_sw_footprint",
            build,
            lambda: get_sw_footprint(sw_build=build, as_of=as_of),
        )

    peer_ring = _most_similar_utilisation_ring(ring_id, as_of)
    if peer_ring is not None:
        _run(
            trace,
            evidence,
            "compare_rings",
            f"{ring_id},{peer_ring}",
            lambda: compare_rings(ring_a=ring_id, ring_b=peer_ring, as_of=as_of),
        )

    transport = _run(
        trace,
        evidence,
        "get_csr_transport",
        ",".join(affected_csrs),
        lambda: get_csr_transport(node_ids=affected_csrs, as_of=as_of),
    )
    transport_rows = [row for ev in transport.evidence for row in ev.rows]
    peak_util = max(
        (
            row["max_util_out_pct"]
            for row in transport_rows
            if row.get("max_util_out_pct") is not None
        ),
        default=None,
    )

    effective_froms = [
        row["effective_from_local"] for row in sw_rows if row.get("effective_from_local")
    ]
    if peak_util is not None and effective_froms:
        before = max(effective_froms)
        window = _find_comparable_load_window(
            affected_csrs, as_of=as_of, before=before, current_peak_util_pct=peak_util
        )
        if window is not None:
            _run(
                trace,
                evidence,
                "utilisation_history",
                ",".join(affected_csrs),
                lambda: utilisation_history(node_ids=affected_csrs, as_of=as_of, window=window),
            )
        else:
            append_trace(
                trace,
                TraceEvent(
                    ts=datetime.now(),
                    node=NODE_NAME,
                    kind="decision",
                    message=(
                        f"no comparable-load window found for {affected_csrs} before {before} -- "
                        "no prior history at a similar peak utilisation exists"
                    ),
                ),
            )

    symptoms = ", ".join(_symptom_phrase(s) for s in incident.top_symptoms)
    if builds and symptoms:
        # A software build was actually found active on these nodes (step 4) --
        # only then is it fair to frame the query around a software upgrade.
        kb_query = (
            f"{symptoms} under heavy load after a router software upgrade to build {builds[0]}"
        )
    elif symptoms:
        kb_query = f"{symptoms} on a transport ring under heavy load"
    else:
        kb_query = "transport ring degradation under heavy load"
    _run(
        trace,
        evidence,
        "search_knowledge",
        kb_query,
        lambda: search_knowledge(query=kb_query, as_of=as_of),
    )

    append_trace(
        trace,
        TraceEvent(
            ts=datetime.now(),
            node=NODE_NAME,
            kind="completed",
            message=f"{len(evidence)} evidence item(s) gathered",
        ),
    )
    return {"evidence": evidence, "trace": trace}
