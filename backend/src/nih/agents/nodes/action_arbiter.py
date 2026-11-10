"""Action arbiter node: deterministic eligibility, LLM-written rationale only.

Where this sits in the flow:
    nih.agents.nodes.hypothesis_ranker -> [this node] ->
    nih.agents.nodes.report_writer.

Role:
    Decide which catalogued action to recommend -- entirely in code, via
    `nih.tools.actions.rank_actions` -- and use the LLM only to narrate *why*
    the already-eligible recommendation makes sense. The LLM is never asked
    which action to pick and can never promote an ineligible one. Also
    answers a "should we do X?" question directly (M5-B): if the supervisor
    extracted a `proposed_action_id`, this node runs `check_action` on it
    deterministically, independent of whichever action ends up recommended.

Reads from state:
    `hypotheses` (the ranked, citation-validated list from
    hypothesis_ranker), `request` (as_of, incident), `triage.proposed_action_id`.

Writes to state:
    `action_assessments`, `recommended_action_id`, `action_rationale`,
    `proposed_action_review`, `trace`, `usage`.

Allowed tools:
    None via LLM tool-calling -- `rank_actions`/`check_action` and
    `nih.tools.topology.get_ring_members` are called directly in Python.

Must NOT:
    Let the LLM choose or override an action's eligibility. The LLM call
    below only produces `action_rationale`'s prose; the recommendation
    itself (`recommended_action_id`) and every assessment's `eligible` flag
    are fully determined before that call is made and are never altered by
    its output. `report_writer` is the only other node allowed to read
    `action_rationale`/`proposed_action_review`.

Key domain notes:
    - `rank_actions` itself does not decide "monitor vs. a real fix" by
      severity (its own docstring: "needs a severity-aware caller"). This
      arbiter's judgment call (M5-B, refined): prefer the lowest-risk-tier
      ELIGIBLE non-monitor action whenever one exists AND the signal is
      strong enough (`incident.severity == "critical"`, or the winning
      hypothesis's own confidence clears `WEAK_SIGNAL_CONFIDENCE_THRESHOLD`)
      -- otherwise recommend `ACT-MONITOR-01` and flag the real fix as a risk
      to watch (a weak/precursor early-warning signal). This is what keeps a
      low-risk, always-eligible `ACT-MONITOR-01` from silently winning every
      L3's ranking, while also not escalating straight to a disruptive fix on
      a borderline early-warning signal.
    - Actions are also assessed for every DISMISSED hypothesis (e.g. the
      primary scenario's "looks like congestion" alternative), not just the winning one,
      so the demo's "obvious" fix (e.g. ACT-STEER-01) still shows up,
      correctly rejected, in the final report -- the recommendation itself
      is still chosen only from the winning hypothesis's own candidates.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from nih.agents.llm_usage import invoke_structured_tracked
from nih.agents.state import IncidentRef, InvestigationState, TraceEvent, UsageRecord
from nih.agents.trace import append_trace
from nih.config.constants import WEAK_SIGNAL_CONFIDENCE_THRESHOLD
from nih.data import dialect
from nih.data.factory import get_backend
from nih.llm.factory import get_chat_model
from nih.tools.actions import ActionAssessment, ActionTargets, check_action, rank_actions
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


def _review_proposed_action(
    proposed_action_id: str | None, targets: ActionTargets, as_of: datetime
) -> ActionAssessment | None:
    """Deterministically assess a question's proposed action, if one was extracted.

    Args:
        proposed_action_id: `state.triage.proposed_action_id`, if the
            supervisor extracted one from the question text.
        targets: The incident's resolved targets.
        as_of: Replay clock.

    Returns:
        The `ActionAssessment`, or `None` if no action was proposed or the
        extracted id wasn't a real catalogued action (degrades gracefully --
        an LLM extraction mistake must not crash the run).
    """
    if proposed_action_id is None:
        return None
    try:
        return check_action(proposed_action_id, targets, as_of)
    except KeyError:
        logger.warning(
            "proposed_action_id not recognized as a catalogued action",
            extra={"proposed_action_id": proposed_action_id},
        )
        return None


def pick_recommendation(
    assessments: list[ActionAssessment],
    incident_severity: Literal["warning", "critical"] | None,
    hypothesis_confidence: float,
) -> ActionAssessment | None:
    """Prefer the lowest-risk eligible non-monitor action, if the signal is strong enough.

    Falls back to `ACT-MONITOR-01` (if eligible) both when nothing else is
    eligible, and when a real fix IS eligible but the signal is weak
    (`incident_severity != "critical"` and `hypothesis_confidence` below
    `WEAK_SIGNAL_CONFIDENCE_THRESHOLD`) -- a precursor/early-warning case
    should be flagged, not escalated straight to a disruptive action.

    Args:
        assessments: One hypothesis's `rank_actions` output (eligible-first,
            risk_tier-ascending within each group).
        incident_severity: The scoped incident's detected severity, if known.
        hypothesis_confidence: The winning hypothesis's own confidence (0-1).

    Returns:
        The chosen `ActionAssessment`, or `None` if nothing is eligible.
    """
    eligible = [a for a in assessments if a.eligible]
    non_monitor = [a for a in eligible if a.action_id != "ACT-MONITOR-01"]
    strong_signal = incident_severity == "critical" or hypothesis_confidence >= (
        WEAK_SIGNAL_CONFIDENCE_THRESHOLD
    )
    if non_monitor and strong_signal:
        return non_monitor[0]
    return eligible[0] if eligible else None


def action_arbiter(state: InvestigationState) -> dict[str, object]:
    """Deterministically assess and recommend an action; LLM writes only the rationale.

    Step 1: build `ActionTargets` from the incident's ring/site scope (if
        any incident is scoped at all).
    Step 2: deterministically review any `proposed_action_id` the supervisor
        extracted from the question -- independent of the winning hypothesis.
    Step 3: find the top (non-dismissed) hypothesis -- nothing further to
        arbitrate without one.
    Step 4: rank candidate actions for the winning hypothesis AND for every
        dismissed alternative (so an "obvious" but wrong fix still shows up,
        correctly rejected, in the final report).
    Step 5: pick the recommendation from the winning hypothesis's own
        candidates only (never from a dismissed alternative's list),
        severity/confidence-aware (see `pick_recommendation`).
    Step 6: ask the LLM for one rationale paragraph for the chosen action --
        its only contribution; eligibility and the choice itself are already
        final.

    Args:
        state: The current `InvestigationState`.

    Returns:
        A partial-state update: `action_assessments` (every assessed
        action, deduplicated by action_id), `recommended_action_id`,
        `action_rationale`, `proposed_action_review`, `trace`, `usage`.
    """
    trace: list[TraceEvent] = []
    usage: list[UsageRecord] = []
    append_trace(
        trace,
        TraceEvent(ts=datetime.now(), node="action_arbiter", kind="started", message="arbitrating"),
    )

    incident = state.request.incident
    if incident is None:
        append_trace(
            trace,
            TraceEvent(
                ts=datetime.now(),
                node="action_arbiter",
                kind="completed",
                message="no incident scoped; no action assessed",
            ),
        )
        return {"action_assessments": [], "trace": trace, "usage": usage}

    as_of = state.request.as_of
    targets = _targets_from_incident(incident, as_of)

    proposed_action_id = state.triage.proposed_action_id if state.triage else None
    proposed_review = _review_proposed_action(proposed_action_id, targets, as_of)
    if proposed_review is not None:
        verdict = "eligible" if proposed_review.eligible else "not eligible"
        append_trace(
            trace,
            TraceEvent(
                ts=datetime.now(),
                node="action_arbiter",
                kind="decision",
                message=f"proposed action {proposed_review.action_id}: {verdict}",
            ),
        )

    top = next((h for h in state.hypotheses if not h.dismissed), None)
    if top is None:
        append_trace(
            trace,
            TraceEvent(
                ts=datetime.now(),
                node="action_arbiter",
                kind="completed",
                message="no actionable hypothesis; no action assessed",
            ),
        )
        return {
            "action_assessments": [],
            "proposed_action_review": proposed_review,
            "trace": trace,
            "usage": usage,
        }

    try:
        top_assessments = rank_actions(top.l3_failure_mode, targets, as_of)
        recommendation = pick_recommendation(top_assessments, incident.severity, top.confidence)
        risk_flagged = None
        if recommendation is not None and recommendation.action_id == "ACT-MONITOR-01":
            risk_flagged = next(
                (a for a in top_assessments if a.eligible and a.action_id != "ACT-MONITOR-01"),
                None,
            )

        by_id: dict[str, ActionAssessment] = {a.action_id: a for a in top_assessments}
        for alt in state.hypotheses:
            if not alt.dismissed or alt.l3_failure_mode == top.l3_failure_mode:
                continue
            for assessment in rank_actions(alt.l3_failure_mode, targets, as_of):
                by_id.setdefault(assessment.action_id, assessment)

        rationale: str | None = None
        if recommendation is not None:
            risk_note = (
                f" A more direct action ({risk_flagged.action_name}, {risk_flagged.action_id}) is "
                "also eligible but not recommended yet -- the signal is still weak/early; mention "
                "this as a risk to watch, not an instruction to act now."
                if risk_flagged is not None
                else ""
            )
            prompt = (
                "Write one short, plain-English paragraph explaining why this action "
                "is the right response. It has ALREADY been determined eligible by "
                "code -- do not re-justify eligibility.\n\n"
                f"Root cause: {top.l3_failure_mode} ({top.root_cause_object})\n"
                f"Action: {recommendation.action_name} ({recommendation.action_id})\n"
                f"Approval required: {recommendation.approval_required}\n"
                f"Verification: {recommendation.verification}{risk_note}"
            )
            narration = invoke_structured_tracked(
                get_chat_model(), ActionNarration, prompt, "action_arbiter", usage
            )
            rationale = narration.rationale
            decision_message = f"recommending {recommendation.action_id}"
            if risk_flagged is not None:
                decision_message += f" (risk flag: {risk_flagged.action_id} eligible, not chosen)"
            append_trace(
                trace,
                TraceEvent(
                    ts=datetime.now(),
                    node="action_arbiter",
                    kind="decision",
                    message=decision_message,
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
        return {
            "action_assessments": [],
            "recommended_action_id": None,
            "proposed_action_review": proposed_review,
            "trace": trace,
            "usage": usage,
        }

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
        "proposed_action_review": proposed_review,
        "trace": trace,
        "usage": usage,
    }
