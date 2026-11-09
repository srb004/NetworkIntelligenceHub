"""Action arbiter node: deterministic eligibility, LLM-written rationale only.

Where this sits in the flow:
    nih.agents.nodes.hypothesis_ranker -> [this node] ->
    nih.agents.nodes.report_writer.

Role:
    Decide which catalogued action to recommend -- entirely in code, via
    `nih.tools.actions.rank_actions` -- and use the LLM only to narrate *why*
    the already-eligible recommendation makes sense. The LLM is never asked
    which action to pick and can never promote an ineligible one.

Reads from state:
    `hypotheses` (the ranked, citation-validated list from
    hypothesis_ranker), `request` (as_of, incident).

Writes to state:
    `action_assessments`, `recommended_action_id`, `action_rationale`, `trace`.

Allowed tools:
    None via LLM tool-calling -- `rank_actions` and
    `nih.tools.topology.get_ring_members` are called directly in Python.

Must NOT:
    Let the LLM choose or override an action's eligibility. The LLM call
    below only produces `action_rationale`'s prose; the recommendation
    itself (`recommended_action_id`) and every assessment's `eligible` flag
    are fully determined before that call is made and are never altered by
    its output. `report_writer` is the only other node allowed to read
    `action_rationale`.

Key domain notes:
    - `rank_actions` itself does not decide "monitor vs. a real fix" by
      severity (its own docstring: "needs a severity-aware caller"). This
      arbiter's judgment call: prefer the lowest-risk-tier ELIGIBLE
      non-monitor action whenever one exists, falling back to
      ACT-MONITOR-01 only when no real remediation is eligible -- this is
      what keeps a low-risk, always-eligible ACT-MONITOR-01 from silently
      winning every L3's ranking (it is risk_tier 0, so a naive "take
      rank_actions()[0]" would always pick it).
    - Actions are also assessed for every DISMISSED hypothesis (e.g. the
      hero's "looks like congestion" alternative), not just the winning one,
      so the demo's "obvious" fix (e.g. ACT-STEER-01) still shows up,
      correctly rejected, in the final report -- the recommendation itself
      is still chosen only from the winning hypothesis's own candidates.
"""

from __future__ import annotations

import logging
from datetime import datetime

from pydantic import BaseModel

from nih.agents.state import IncidentRef, InvestigationState, TraceEvent
from nih.agents.trace import append_trace
from nih.data import dialect
from nih.data.factory import get_backend
from nih.llm.factory import get_chat_model
from nih.tools.actions import ActionAssessment, ActionTargets, rank_actions
from nih.tools.topology import get_ring_members

logger = logging.getLogger(__name__)


class ActionNarration(BaseModel):
    """Structured-output schema for the arbiter's single rationale-writing call."""

    rationale: str


def _resolve_cells_for_sites(site_ids: list[str]) -> list[str]:
    """Every cell at `site_ids`, via `dim_cell` -- the grain ACT-STEER-01/ACT-CELL-RST-01 need.

    Called directly against the data backend (not through an LLM tool) --
    this is target resolution for the deterministic arbiter, not evidence
    gathering.
    """
    if not site_ids:
        return []
    backend = get_backend()
    where_sql, params = dialect.in_clause("site_id", site_ids, "site")
    df = backend.query(f"SELECT cell_id FROM {backend.table('dim_cell')} WHERE {where_sql}", params)
    return sorted(df["cell_id"].dropna().unique()) if not df.empty else []


def _targets_from_incident(incident: IncidentRef, as_of: datetime) -> ActionTargets:
    """Build `ActionTargets` from an incident's ring/site scope.

    Resolves the ring's member CSRs (`node_ids`) via `get_ring_members`, and
    every cell at the incident's sites (`cell_ids`) via `dim_cell` -- between
    the two, every action's precondition checker has the target grain it
    needs (CSR-grain for transport actions, cell-grain for RAN actions).

    Args:
        incident: The investigation's scoped incident.
        as_of: Replay clock.

    Returns:
        `ActionTargets` with `site_ids` from the incident directly, `node_ids`
        resolved from ring membership (if the incident has a ring), and
        `cell_ids` resolved from site membership.
    """
    node_ids: list[str] = []
    if incident.ring_id:
        result = get_ring_members(incident.ring_id, as_of)
        if result.evidence:
            node_ids = sorted(
                {row["csr_id"] for row in result.evidence[0].rows if row.get("csr_id")}
            )
    cell_ids = _resolve_cells_for_sites(incident.site_ids)
    return ActionTargets(site_ids=incident.site_ids, node_ids=node_ids, cell_ids=cell_ids)


def pick_recommendation(assessments: list[ActionAssessment]) -> ActionAssessment | None:
    """Prefer the lowest-risk eligible non-monitor action; fall back to monitor-only.

    Args:
        assessments: One hypothesis's `rank_actions` output (eligible-first,
            risk_tier-ascending within each group).

    Returns:
        The chosen `ActionAssessment`, or `None` if nothing is eligible.
    """
    eligible = [a for a in assessments if a.eligible]
    non_monitor = [a for a in eligible if a.action_id != "ACT-MONITOR-01"]
    if non_monitor:
        return non_monitor[0]
    return eligible[0] if eligible else None


def action_arbiter(state: InvestigationState) -> dict[str, object]:
    """Deterministically assess and recommend an action; LLM writes only the rationale.

    Step 1: find the top (non-dismissed) hypothesis -- nothing to arbitrate
        without one.
    Step 2: build `ActionTargets` from the incident's ring/site scope.
    Step 3: rank candidate actions for the winning hypothesis AND for every
        dismissed alternative (so an "obvious" but wrong fix still shows up,
        correctly rejected, in the final report).
    Step 4: pick the recommendation from the winning hypothesis's own
        candidates only (never from a dismissed alternative's list).
    Step 5: ask the LLM for one rationale paragraph for the chosen action --
        its only contribution; eligibility and the choice itself are already
        final.

    Args:
        state: The current `InvestigationState`.

    Returns:
        A partial-state update: `action_assessments` (every assessed
        action, deduplicated by action_id), `recommended_action_id`,
        `action_rationale`, `trace`.
    """
    trace: list[TraceEvent] = []
    append_trace(
        trace,
        TraceEvent(ts=datetime.now(), node="action_arbiter", kind="started", message="arbitrating"),
    )

    top = next((h for h in state.hypotheses if not h.dismissed), None)
    incident = state.request.incident
    if top is None or incident is None:
        append_trace(
            trace,
            TraceEvent(
                ts=datetime.now(),
                node="action_arbiter",
                kind="completed",
                message="no actionable hypothesis; no action assessed",
            ),
        )
        return {"action_assessments": [], "trace": trace}

    try:
        as_of = state.request.as_of
        targets = _targets_from_incident(incident, as_of)

        top_assessments = rank_actions(top.l3_failure_mode, targets, as_of)
        recommendation = pick_recommendation(top_assessments)

        by_id: dict[str, ActionAssessment] = {a.action_id: a for a in top_assessments}
        for alt in state.hypotheses:
            if not alt.dismissed or alt.l3_failure_mode == top.l3_failure_mode:
                continue
            for assessment in rank_actions(alt.l3_failure_mode, targets, as_of):
                by_id.setdefault(assessment.action_id, assessment)

        rationale: str | None = None
        if recommendation is not None:
            model = get_chat_model().with_structured_output(ActionNarration)
            prompt = (
                "Write one short, plain-English paragraph explaining why this action "
                "is the right response. It has ALREADY been determined eligible by "
                "code -- do not re-justify eligibility or mention alternatives.\n\n"
                f"Root cause: {top.l3_failure_mode} ({top.root_cause_object})\n"
                f"Action: {recommendation.action_name} ({recommendation.action_id})\n"
                f"Approval required: {recommendation.approval_required}\n"
                f"Verification: {recommendation.verification}"
            )
            narration = model.invoke(prompt)
            assert isinstance(narration, ActionNarration)
            rationale = narration.rationale
            append_trace(
                trace,
                TraceEvent(
                    ts=datetime.now(),
                    node="action_arbiter",
                    kind="decision",
                    message=f"recommending {recommendation.action_id}",
                ),
            )
        else:
            append_trace(
                trace,
                TraceEvent(
                    ts=datetime.now(),
                    node="action_arbiter",
                    kind="decision",
                    message="no eligible action found",
                ),
            )
    except Exception as exc:
        logger.warning("action_arbiter degraded", extra={"error": str(exc)})
        append_trace(
            trace,
            TraceEvent(
                ts=datetime.now(),
                node="action_arbiter",
                kind="error",
                message=f"action assessment failed: {exc}",
            ),
        )
        return {"action_assessments": [], "recommended_action_id": None, "trace": trace}

    append_trace(
        trace,
        TraceEvent(
            ts=datetime.now(),
            node="action_arbiter",
            kind="completed",
            message=f"{len(by_id)} action(s) assessed",
        ),
    )
    return {
        "action_assessments": list(by_id.values()),
        "recommended_action_id": recommendation.action_id if recommendation else None,
        "action_rationale": rationale,
        "trace": trace,
    }
