"""Report writer node: assemble the final, cited `RCAReport`.

Where this sits in the flow:
    nih.agents.nodes.action_arbiter -> [this node] -> `InvestigationState.report`
    (the graph's terminal output; nih.api/M6 serializes this for the UI).

Role:
    Write the narrative parts of the report (summary, propagation timeline,
    customer-impact summary) via one structured-output call, then assemble
    everything else -- the evidence table, red herrings, the discriminator
    scorecard, the proposed-action review, and the recommended/rejected
    actions -- as a pure, deterministic projection of state already computed
    by earlier nodes. Renders the markdown version without any further LLM
    call.

Reads from state:
    `hypotheses`, `evidence`, `discriminator_scorecard`,
    `ranker_agreement_ratio`, `action_assessments`, `recommended_action_id`,
    `action_rationale`, `proposed_action_review`, `request` (incident, as_of).

Writes to state:
    `report`, `trace`, `usage`.

Allowed tools:
    None -- this node reasons only over state already gathered by earlier
    nodes; it never calls `nih.tools` itself.

Must NOT:
    Alter which action is recommended or rejected, or invent a number not
    already present in `state.evidence`/`state.hypotheses`/
    `state.action_assessments` -- the structured-output call only produces
    prose (`summary`, `propagation_timeline`'s descriptions,
    `customer_impact_summary`); its cited evidence_ids are still validated
    against `state.evidence` before being kept, same as hypothesis_ranker.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from nih.agents.discriminators import DiscriminatorResult, discriminator_markdown
from nih.agents.llm_usage import invoke_structured_tracked
from nih.agents.state import (
    EvidenceRow,
    Hypothesis,
    InvestigationState,
    RCAReport,
    RecommendedAction,
    RejectedAction,
    TimelineEntry,
    TraceEvent,
    UsageRecord,
)
from nih.agents.trace import append_trace
from nih.agents.validators import validate_citations
from nih.llm.factory import get_chat_model
from nih.tools.actions import ActionAssessment

_NO_FAULT_HYPOTHESIS = Hypothesis(
    hypothesis_id="no-fault",
    l1_domain="Non-network",
    l2_subdomain="No trouble found",
    l3_failure_mode="No trouble found",
    root_cause_object="no anomaly detected in network data at this as_of",
    confidence=1.0,
    narrative=(
        "No candidate incident was detected, and/or no specialist finding supported "
        "a network root cause at this as_of."
    ),
)


class RCAReportDraft(BaseModel):
    """Structured-output schema for the report writer's narrative-only call."""

    summary: str
    propagation_timeline: list[TimelineEntry] = Field(default_factory=list)
    customer_impact_summary: str


def _render_findings_and_hypotheses(state: InvestigationState) -> str:
    """Render the winning hypothesis plus every dismissed alternative, for the prompt."""
    lines = []
    for h in state.hypotheses:
        tag = "DISMISSED" if h.dismissed else "WINNING"
        lines.append(
            f"[{tag}] {h.l1_domain}/{h.l2_subdomain}/{h.l3_failure_mode} "
            f"({h.root_cause_object}, confidence={h.confidence:.2f}): {h.narrative}"
            + (f" -- dismissed because: {h.dismissed_reason}" if h.dismissed_reason else "")
        )
    return "\n".join(lines) if lines else "(no hypotheses)"


def _evidence_table(state: InvestigationState) -> list[EvidenceRow]:
    """Project `state.evidence` into the report's evidence-table rows."""
    return [
        EvidenceRow(
            evidence_id=e.evidence_id,
            title=e.title,
            summary=e.summary,
            verdict=e.verdict,
            tool_name=e.tool_name,
        )
        for e in state.evidence.values()
    ]


def _rejection_reason(assessment: ActionAssessment, is_eligible_but_unchosen: bool) -> str:
    """Build a code-derived (never LLM-written) reason an action was not recommended."""
    if is_eligible_but_unchosen:
        return "eligible, but a more direct remediation was recommended instead"
    failed = "; ".join(
        f"{c.rule_text} (observed {c.observed_value!r}, threshold {c.threshold!r})"
        for c in assessment.failed_checks
    )
    return f"not eligible: {failed}" if failed else "not eligible"


def _recommended_and_rejected(
    state: InvestigationState,
) -> tuple[RecommendedAction | None, list[RejectedAction]]:
    """Project `state.action_assessments` + `recommended_action_id` into the report shape."""
    if state.recommended_action_id is None:
        rejected = [
            RejectedAction(
                action_id=a.action_id,
                action_name=a.action_name,
                reason=_rejection_reason(a, is_eligible_but_unchosen=False),
            )
            for a in state.action_assessments
        ]
        return None, rejected

    chosen = next(a for a in state.action_assessments if a.action_id == state.recommended_action_id)
    recommended = RecommendedAction(
        action_id=chosen.action_id,
        action_name=chosen.action_name,
        rationale=state.action_rationale or f"{chosen.action_name} is recommended.",
        approval_required=chosen.approval_required,
        risk_tier=chosen.risk_tier,
        blast_radius_limit=chosen.blast_radius_limit,
    )
    rejected = [
        RejectedAction(
            action_id=a.action_id,
            action_name=a.action_name,
            reason=_rejection_reason(a, is_eligible_but_unchosen=a.eligible),
        )
        for a in state.action_assessments
        if a.action_id != chosen.action_id
    ]
    return recommended, rejected


def _render_proposed_action_section(review: ActionAssessment | None) -> list[str]:
    """Render the "## Proposed Action Review" section -- only present if a question asked."""
    if review is None:
        return []
    lines = ["", "## Proposed Action Review"]
    if review.eligible:
        lines.append(f"**Yes** -- {review.action_name} ({review.action_id}) is eligible.")
    else:
        failed = "; ".join(
            f"{c.rule_text} (observed {c.observed_value!r}, threshold {c.threshold!r})"
            for c in review.failed_checks
        )
        lines.append(
            f"**No** -- {review.action_name} ({review.action_id}) is not eligible: {failed}"
        )
    return lines


def _render_markdown(
    incident_id: str | None,
    summary: str,
    root_cause: Hypothesis,
    timeline: list[TimelineEntry],
    evidence_table: list[EvidenceRow],
    red_herrings: list[Hypothesis],
    discriminator_scorecard: list[DiscriminatorResult],
    recommended: RecommendedAction | None,
    rejected: list[RejectedAction],
    proposed_action_review: ActionAssessment | None,
    customer_impact_summary: str,
) -> str:
    """Deterministically render the report as markdown (no LLM call -- directly testable)."""
    title = f"# RCA Report{f' -- {incident_id}' if incident_id else ''}"
    lines = [title, "", "## Summary", summary, ""]

    lines += [
        "## Root Cause",
        f"**{root_cause.l1_domain} / {root_cause.l2_subdomain} / {root_cause.l3_failure_mode}**",
        f"{root_cause.root_cause_object} (confidence {root_cause.confidence:.2f})",
        "",
        root_cause.narrative,
        "",
        "## Propagation / Timeline",
    ]
    for t in timeline:
        cite = f" (evidence: {', '.join(t.evidence_ids)})" if t.evidence_ids else ""
        lines.append(f"- {t.ts_local:%Y-%m-%d %H:%M}: {t.description}{cite}")
    if not timeline:
        lines.append("(none)")

    lines += ["", "## Evidence", "| evidence_id | title | verdict | summary |", "|---|---|---|---|"]
    for row in evidence_table:
        lines.append(f"| {row.evidence_id} | {row.title} | {row.verdict or '-'} | {row.summary} |")

    lines += ["", "## Red Herrings Dismissed"]
    if red_herrings:
        for h in red_herrings:
            lines.append(f"- **{h.l3_failure_mode}**: {h.dismissed_reason or '(no reason given)'}")
    else:
        lines.append("(none)")

    lines += [
        "",
        "## Why This Cause, Not The Others",
        discriminator_markdown(discriminator_scorecard),
    ]

    lines += ["", "## Recommended Action"]
    if recommended:
        lines.append(
            f"**{recommended.action_name} ({recommended.action_id})** -- "
            f"approval required: {recommended.approval_required}"
        )
        lines.append(recommended.rationale)
    else:
        lines.append("No eligible action identified; monitor only.")

    lines += ["", "## Rejected Actions"]
    if rejected:
        for r in rejected:
            lines.append(f"- **{r.action_name} ({r.action_id})**: {r.reason}")
    else:
        lines.append("(none)")

    lines += _render_proposed_action_section(proposed_action_review)
    lines += ["", "## Customer Impact", customer_impact_summary]
    return "\n".join(lines)


def _no_fault_report(state: InvestigationState, red_herrings: list[Hypothesis]) -> RCAReport:
    """Build the minimal report for a run with no winning hypothesis."""
    evidence_table = _evidence_table(state)
    markdown = _render_markdown(
        incident_id=None,
        summary=_NO_FAULT_HYPOTHESIS.narrative,
        root_cause=_NO_FAULT_HYPOTHESIS,
        timeline=[],
        evidence_table=evidence_table,
        red_herrings=red_herrings,
        discriminator_scorecard=state.discriminator_scorecard,
        recommended=None,
        rejected=[],
        proposed_action_review=state.proposed_action_review,
        customer_impact_summary="No customer impact identified.",
    )
    return RCAReport(
        incident_id=None,
        summary=_NO_FAULT_HYPOTHESIS.narrative,
        root_cause=_NO_FAULT_HYPOTHESIS,
        propagation_timeline=[],
        evidence_table=evidence_table,
        red_herrings=red_herrings,
        discriminator_scorecard=state.discriminator_scorecard,
        ranker_agreement_ratio=state.ranker_agreement_ratio,
        recommended_action=None,
        rejected_actions=[],
        proposed_action_review=state.proposed_action_review,
        customer_impact_summary="No customer impact identified.",
        markdown=markdown,
        generated_at=datetime.now(),
    )


def report_writer(state: InvestigationState) -> dict[str, object]:
    """Assemble the final `RCAReport` from every earlier node's state.

    Step 1: if no winning (non-dismissed) hypothesis exists, write the
        minimal "no fault found" report and stop there.
    Step 2: one structured-output call for the narrative-only fields
        (summary, propagation timeline, customer impact).
    Step 3: validate every timeline entry's cited evidence_ids against
        `state.evidence`.
    Step 4: project the evidence table, discriminator scorecard, proposed-
        action review, and the recommended/rejected actions purely from
        state (no further LLM involvement).
    Step 5: render markdown deterministically.

    Args:
        state: The current `InvestigationState`.

    Returns:
        A partial-state update: `report`, `trace`, `usage`.
    """
    trace: list[TraceEvent] = []
    usage: list[UsageRecord] = []
    append_trace(
        trace,
        TraceEvent(
            ts=datetime.now(), node="report_writer", kind="started", message="writing report"
        ),
    )
    red_herrings = [h for h in state.hypotheses if h.dismissed]
    winning = [h for h in state.hypotheses if not h.dismissed]

    if not winning:
        report = _no_fault_report(state, red_herrings)
        append_trace(
            trace,
            TraceEvent(
                ts=datetime.now(),
                node="report_writer",
                kind="completed",
                message="no winning hypothesis; wrote no-fault report",
            ),
        )
        return {"report": report, "trace": trace, "usage": usage}

    root_cause = winning[0]
    recommended, rejected = _recommended_and_rejected(state)

    prompt = (
        "Write the narrative sections of an RCA report: a short executive summary, "
        "a propagation/timeline list (each entry citing evidence_ids that appear "
        "below -- never invent one), and a customer-impact summary. The recommended "
        "action is already decided; describe it factually if you mention it, but do "
        "not re-justify or alter it.\n\n"
        f"Hypotheses:\n{_render_findings_and_hypotheses(state)}\n\n"
        f"Recommended action: "
        f"{recommended.action_name if recommended else 'none eligible'}\n\n"
        f"Known evidence_ids: {sorted(state.evidence)}"
    )
    draft = invoke_structured_tracked(
        get_chat_model(), RCAReportDraft, prompt, "report_writer", usage
    )

    timeline = [
        entry.model_copy(
            update={"evidence_ids": validate_citations(entry.evidence_ids, state.evidence)}
        )
        for entry in draft.propagation_timeline
    ]
    evidence_table = _evidence_table(state)

    markdown = _render_markdown(
        incident_id=state.request.incident.incident_id if state.request.incident else None,
        summary=draft.summary,
        root_cause=root_cause,
        timeline=timeline,
        evidence_table=evidence_table,
        red_herrings=red_herrings,
        discriminator_scorecard=state.discriminator_scorecard,
        recommended=recommended,
        rejected=rejected,
        proposed_action_review=state.proposed_action_review,
        customer_impact_summary=draft.customer_impact_summary,
    )

    report = RCAReport(
        incident_id=state.request.incident.incident_id if state.request.incident else None,
        summary=draft.summary,
        root_cause=root_cause,
        propagation_timeline=timeline,
        evidence_table=evidence_table,
        red_herrings=red_herrings,
        discriminator_scorecard=state.discriminator_scorecard,
        ranker_agreement_ratio=state.ranker_agreement_ratio,
        recommended_action=recommended,
        rejected_actions=rejected,
        proposed_action_review=state.proposed_action_review,
        customer_impact_summary=draft.customer_impact_summary,
        markdown=markdown,
        generated_at=datetime.now(),
    )
    append_trace(
        trace,
        TraceEvent(
            ts=datetime.now(), node="report_writer", kind="completed", message="report written"
        ),
    )
    return {"report": report, "trace": trace, "usage": usage}
