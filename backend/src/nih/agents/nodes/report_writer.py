"""Report writer node: assemble the final, cited `RCAReport`.

Where this sits in the flow:
    nih.agents.nodes.action_arbiter -> [this node] -> `InvestigationState.report`
    (the graph's terminal output; nih.api/M6 serializes this for the UI).

Role:
    Write only the prose parts of the report (the story-first 3-block
    summary's headline/expected-outcome/prevention-bullet text, and the
    customer-impact summary) via one structured-output call, then assemble
    everything else -- the evidence table (ordinal-numbered, cited-first),
    the propagation timeline (built deterministically from evidence rows,
    no LLM call), the appendix (ruled-out/inconclusive hypotheses, the
    discriminator scorecard, other evidence, run metadata), and the
    recommended/rejected actions -- as a pure, deterministic projection of
    state already computed by earlier nodes. Renders the markdown version
    without any further LLM call.

Reads from state:
    `hypotheses`, `evidence`, `findings`, `discriminator_scorecard`,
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
    prose (summary headline/expected-outcome/prevention bullets, customer
    impact summary); its cited evidence_ids are still validated against
    `state.evidence` before being kept, same as hypothesis_ranker. Every
    evidence_id in any rendered text (summary, timeline, appendix, markdown)
    must appear only as a `[E#]`/`[#]` citation, never as the raw composite
    evidence_id string -- raw ids stay in the JSON evidence_ids fields the
    frontend already turns into chips.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field

from nih.agents.discriminators import DiscriminatorResult, discriminator_markdown
from nih.agents.llm_usage import invoke_structured_tracked
from nih.agents.state import (
    EvidenceRow,
    FuturePreventionBlock,
    Hypothesis,
    InvestigationState,
    RCAReport,
    RecommendedAction,
    RejectedAction,
    ReportAppendix,
    ResolveNowBlock,
    RootCauseBlock,
    RunMetadata,
    StructuredSummary,
    SummaryEvidenceBullet,
    TimelineEntry,
    TraceEvent,
    UsageRecord,
)
from nih.agents.timeline import build_timeline, validate_timeline_entries
from nih.agents.trace import append_trace
from nih.agents.validators import validate_citations
from nih.llm.factory import get_chat_model
from nih.tools.actions import ActionAssessment
from nih.tools.evidence import Evidence

_SUMMARY_BLOCK_WORD_LIMIT = 70
# Root-cause block = headline + 3 evidence bullets: 70 words cut bullets mid-sentence
# ("…indicating a", seen 10 Nov). The prompt asks for <= 22 words per bullet.
_ROOT_CAUSE_BLOCK_WORD_LIMIT = 110

# `agents/prompts/report_writer.md` is this node's system prompt (same convention
# as `_specialist_base.py`'s `_PROMPTS_DIR` for the specialists) -- in particular
# its "Choosing the 3 evidence bullets" section, which the inline prompt below
# does not duplicate.
_PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
_SYSTEM_PROMPT = (_PROMPTS_DIR / "report_writer.md").read_text(encoding="utf-8")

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


class _RootCauseDraft(BaseModel):
    """LLM-written prose for summary block 1 -- confidence comes from the hypothesis, not here."""

    headline: str
    evidence_bullets: list[SummaryEvidenceBullet] = Field(default_factory=list)


class _ResolveNowDraft(BaseModel):
    """LLM-written prose for summary block 2 -- the action/approver/verification are code-set."""

    expected_outcome: str


class _FuturePreventionDraft(BaseModel):
    """LLM-written prose for summary block 3: 3-4 general prevention bullets."""

    bullets: list[str] = Field(default_factory=list)


class RCAReportDraft(BaseModel):
    """Structured-output schema for the report writer's narrative-only call."""

    root_cause: _RootCauseDraft
    resolve_now: _ResolveNowDraft
    future_prevention: _FuturePreventionDraft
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


def _cited_evidence_order(
    root_cause: Hypothesis, discriminator_scorecard: list[DiscriminatorResult]
) -> list[str]:
    """The root cause's own cited evidence_ids, deduplicated, first-citation order first.

    Also folds in the winning L3's own discriminator-check evidence_ids
    (e.g. `preceding_software_change`'s matched change/software-state rows).
    These are deterministic proof the scorecard already computed independently
    of what the ranker's own LLM-written `supporting_evidence_ids` happened to
    list -- without this, the report's evidence/timeline could omit the exact
    evidence that made the scorecard itself say "supports" this cause, purely
    because the ranker's citation list varies run to run.
    """
    seen: list[str] = []
    for eid in [*root_cause.supporting_evidence_ids, *root_cause.contradicting_evidence_ids]:
        if eid not in seen:
            seen.append(eid)
    scorecard = next(
        (d for d in discriminator_scorecard if d.l3_failure_mode == root_cause.l3_failure_mode),
        None,
    )
    if scorecard is not None:
        for check in scorecard.checks:
            for eid in check.evidence_ids:
                if eid not in seen:
                    seen.append(eid)
    return seen


def _evidence_table(state: InvestigationState, cited_order: list[str]) -> list[EvidenceRow]:
    """Project `state.evidence` into ordinal-numbered rows, cited evidence first.

    The ordinal assigned here is the single source of truth for every
    `[E#]`/`[#]` citation in the UI and the markdown export -- it is never
    renumbered per tab, so an "other evidence" row in the Appendix keeps the
    same number a Summary citation of it would have used.
    """
    cited_set = set(cited_order)
    ordered_ids = [eid for eid in cited_order if eid in state.evidence]
    ordered_ids += [eid for eid in state.evidence if eid not in cited_set]
    rows = []
    for ordinal, eid in enumerate(ordered_ids, start=1):
        e = state.evidence[eid]
        rows.append(
            EvidenceRow(
                evidence_id=e.evidence_id,
                title=e.title,
                summary=e.summary,
                verdict=e.verdict,
                tool_name=e.tool_name,
                ordinal=ordinal,
                importance="cited" if eid in cited_set else "other",
            )
        )
    return rows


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
        verification=chosen.verification,
        rollback=chosen.rollback,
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


def _trim_to_word_limit(parts: list[str], limit: int) -> list[str]:
    """Trim `parts` (summed word count) down to `limit`, shortening the longest part first.

    A safety net behind the prompt's own "<=70 words" instruction -- the
    draft usually already complies, this just guarantees it.
    """
    words = [p.split() for p in parts]
    trimmed = [False] * len(words)
    while sum(len(w) for w in words) > limit:
        longest = max(range(len(words)), key=lambda i: len(words[i]))
        if not words[longest]:
            break
        words[longest].pop()
        trimmed[longest] = True
    # Mark a cut visibly instead of leaving a dangling "...indicating a".
    return [" ".join(w) + ("…" if t and w else "") for w, t in zip(words, trimmed, strict=True)]


def _alternative_text(
    recommended: RecommendedAction | None, assessments: list[ActionAssessment]
) -> str:
    """The "alternative" line of the Resolve-now block: the next ELIGIBLE remediation.

    Previously this showed the recommended action's own *undo* step (e.g. "Revert to
    SB-DEFAULT"), which reads as if reverting were an alternative fix -- wrong (seen in
    the 10 Nov primary scenario export). Prefer another eligible, non-monitor action (e.g. the
    software rollback); fall back to monitoring only if nothing else is eligible.
    """
    if recommended is None:
        return "No eligible action identified; monitor only."
    # Prefer an eligible action from the SAME action family as the recommendation
    # (ACT-CSR-QOS-01 -> ACT-CSR-RB-01): an alternative remedy for the same fault.
    # A generic action (e.g. field dispatch, picked by risk tier alone on 10 Nov)
    # is only a last resort.
    family = recommended.action_id.split("-")[1] if "-" in recommended.action_id else ""
    candidates = [
        a
        for a in assessments
        if a.eligible and a.action_id != recommended.action_id and "MONITOR" not in a.action_id
    ]
    candidates.sort(key=lambda a: (a.action_id.split("-")[1] != family, a.risk_tier))
    for a in candidates:
        return f"{a.action_name} ({a.action_id}), approval: {a.approval_required}"
    return "Monitor only if the action cannot be approved in time."


def _build_summary(
    draft: RCAReportDraft,
    root_cause: Hypothesis,
    recommended: RecommendedAction | None,
    evidence: dict[str, Evidence],
    assessments: list[ActionAssessment] | None = None,
) -> StructuredSummary:
    """Compose the final `StructuredSummary` from the LLM's prose + code-decided facts.

    Confidence, the action id/approver/verification/alternative, and every
    evidence_bullet's evidence_ids are set or validated here -- the LLM only
    contributes the headline, expected_outcome, and prevention bullet text.
    """
    bullets = [
        b.model_copy(update={"evidence_ids": validate_citations(b.evidence_ids, evidence)})
        for b in draft.root_cause.evidence_bullets
    ]
    headline, *bullet_texts = _trim_to_word_limit(
        [draft.root_cause.headline, *(b.text for b in bullets)], _ROOT_CAUSE_BLOCK_WORD_LIMIT
    )
    bullets = [b.model_copy(update={"text": t}) for b, t in zip(bullets, bullet_texts, strict=True)]

    expected_outcome, alternative = _trim_to_word_limit(
        [
            draft.resolve_now.expected_outcome,
            _alternative_text(recommended, assessments or []),
        ],
        _SUMMARY_BLOCK_WORD_LIMIT,
    )
    prevention_bullets = _trim_to_word_limit(
        list(draft.future_prevention.bullets)[:4], _SUMMARY_BLOCK_WORD_LIMIT
    )

    return StructuredSummary(
        root_cause=RootCauseBlock(
            headline=headline, confidence=root_cause.confidence, evidence_bullets=bullets
        ),
        resolve_now=ResolveNowBlock(
            action_id=recommended.action_id if recommended else None,
            action_name=recommended.action_name if recommended else None,
            approver=recommended.approval_required if recommended else None,
            expected_outcome=expected_outcome,
            verification=recommended.verification if recommended else "",
            alternative=alternative,
        ),
        future_prevention=FuturePreventionBlock(bullets=prevention_bullets),
    )


def _footnote_text(text: str, ordinal_by_id: dict[str, int]) -> str:
    """Replace every literal evidence_id substring in `text` with a `[n]` footnote marker.

    The report's JSON fields keep the raw evidence_id substrings (the
    frontend's `CitationText` turns those into `[E#]` chips); only the
    markdown export needs the plain-text `[n]` footnote form.
    """
    for evidence_id, ordinal in sorted(ordinal_by_id.items(), key=lambda kv: -len(kv[0])):
        text = text.replace(evidence_id, f"[{ordinal}]")
    return text


def _render_summary_markdown(
    summary: StructuredSummary, ordinal_by_id: dict[str, int]
) -> list[str]:
    """Render the 3-block summary as markdown, converting evidence_ids to `[n]` footnotes."""

    def foot(text: str) -> str:
        return _footnote_text(text, ordinal_by_id)

    rc = summary.root_cause
    lines = [
        "## Most Likely Root Cause",
        f"{foot(rc.headline)} (confidence {rc.confidence:.2f})",
    ]
    for bullet in rc.evidence_bullets:
        lines.append(f"- {foot(bullet.text)}")

    resolve = summary.resolve_now
    lines += ["", "## How To Resolve It Now"]
    if resolve.action_name:
        lines.append(
            f"**{resolve.action_name} ({resolve.action_id})** -- approval: {resolve.approver}"
        )
        lines.append(foot(resolve.expected_outcome))
        lines.append(f"Verification: {foot(resolve.verification)}")
        lines.append(f"Alternative: {foot(resolve.alternative)}")
    else:
        lines.append(
            foot(resolve.expected_outcome) or "No eligible action identified; monitor only."
        )

    lines += ["", "## How To Handle It In The Future"]
    for prevention_bullet in summary.future_prevention.bullets:
        lines.append(f"- {foot(prevention_bullet)}")
    return lines


def _render_appendix_markdown(appendix: ReportAppendix, ordinal_by_id: dict[str, int]) -> list[str]:
    """Render the Appendix's 5 sections as markdown, converting evidence_ids to `[n]` footnotes."""

    def foot(text: str) -> str:
        return _footnote_text(text, ordinal_by_id)

    lines = ["", "## Appendix", "", "### Ruled-Out Alternatives"]
    if appendix.ruled_out:
        for h in appendix.ruled_out:
            lines.append(
                f"- **{h.l3_failure_mode}**: {foot(h.dismissed_reason or '(no reason given)')}"
            )
    else:
        lines.append("(none)")

    lines += ["", "### Inconclusive Hypotheses"]
    if appendix.inconclusive:
        for h in appendix.inconclusive:
            lines.append(
                f"- **{h.l3_failure_mode}** (confidence {h.confidence:.2f}): {foot(h.narrative)}"
            )
    else:
        lines.append("(none)")

    lines += [
        "",
        "### Discriminator Scorecard",
        discriminator_markdown(appendix.discriminator_scorecard),
    ]

    lines += ["", "### Other Evidence"]
    if appendix.other_evidence_ids:
        others = ", ".join(
            f"[{ordinal_by_id[eid]}]" for eid in appendix.other_evidence_ids if eid in ordinal_by_id
        )
        lines.append(others or "(none)")
    else:
        lines.append("(none)")

    meta = appendix.run_metadata
    agreement = meta.ranker_agreement_ratio
    lines += [
        "",
        "### Run Metadata",
        f"- as_of: {meta.as_of}",
        f"- incident_id: {meta.incident_id or '(none)'}",
        f"- ranker_agreement_ratio: {agreement if agreement is not None else '(n/a)'}",
        f"- generated_at: {meta.generated_at}",
    ]
    return lines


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
    summary: StructuredSummary,
    root_cause: Hypothesis,
    timeline: list[TimelineEntry],
    evidence_table: list[EvidenceRow],
    appendix: ReportAppendix,
    recommended: RecommendedAction | None,
    rejected: list[RejectedAction],
    proposed_action_review: ActionAssessment | None,
    customer_impact_summary: str,
) -> str:
    """Deterministically render the report as markdown (no LLM call -- directly testable).

    Section order follows the story-first spec: the 3 summary blocks first,
    then Evidence, Actions, Timeline, Appendix.
    """
    ordinal_by_id = {row.evidence_id: row.ordinal for row in evidence_table}

    def foot(text: str) -> str:
        return _footnote_text(text, ordinal_by_id)

    title = f"# RCA Report{f' -- {incident_id}' if incident_id else ''}"
    lines = [title, ""]
    lines += _render_summary_markdown(summary, ordinal_by_id)

    lines += [
        "",
        "## Evidence",
        "| # | title | verdict | summary |",
        "|---|---|---|---|",
    ]
    for row in evidence_table:
        if row.importance == "cited":
            lines.append(f"| {row.ordinal} | {row.title} | {row.verdict or '-'} | {row.summary} |")

    lines += ["", "## Recommended Action"]
    if recommended:
        lines.append(
            f"**{recommended.action_name} ({recommended.action_id})** -- "
            f"approval required: {recommended.approval_required}"
        )
        lines.append(foot(recommended.rationale))
    else:
        lines.append("No eligible action identified; monitor only.")

    lines += ["", "## Rejected Actions"]
    if rejected:
        for r in rejected:
            lines.append(f"- **{r.action_name} ({r.action_id})**: {foot(r.reason)}")
    else:
        lines.append("(none)")

    lines += _render_proposed_action_section(proposed_action_review)
    lines += ["", "## Customer Impact", foot(customer_impact_summary)]

    lines += ["", "## Timeline"]
    for t in timeline:
        cite = (
            f" {', '.join(f'[{ordinal_by_id[e]}]' for e in t.evidence_ids if e in ordinal_by_id)}"
            if t.evidence_ids
            else ""
        )
        lines.append(f"- {t.ts_local:%Y-%m-%d %H:%M}: {foot(t.description)}{cite}")
    if not timeline:
        lines.append("(none)")

    lines += _render_appendix_markdown(appendix, ordinal_by_id)

    lines += [
        "",
        "## Root Cause Detail",
        f"{root_cause.root_cause_object}",
        "",
        foot(root_cause.narrative),
    ]
    return "\n".join(lines)


def _build_appendix(
    state: InvestigationState,
    inconclusive: list[Hypothesis],
    ruled_out: list[Hypothesis],
    other_evidence_ids: list[str],
) -> ReportAppendix:
    return ReportAppendix(
        ruled_out=ruled_out,
        inconclusive=inconclusive,
        discriminator_scorecard=state.discriminator_scorecard,
        other_evidence_ids=other_evidence_ids,
        run_metadata=RunMetadata(
            as_of=state.request.as_of,
            incident_id=state.request.incident.incident_id if state.request.incident else None,
            ranker_agreement_ratio=state.ranker_agreement_ratio,
            generated_at=datetime.now(),
        ),
    )


def _no_fault_summary(state: InvestigationState) -> StructuredSummary:
    return StructuredSummary(
        root_cause=RootCauseBlock(headline=_NO_FAULT_HYPOTHESIS.narrative, confidence=1.0),
        resolve_now=ResolveNowBlock(
            expected_outcome="No action needed; continue normal monitoring."
        ),
        future_prevention=FuturePreventionBlock(
            bullets=["Keep standard monitoring and alerting in place."]
        ),
    )


def _no_fault_report(state: InvestigationState, red_herrings: list[Hypothesis]) -> RCAReport:
    """Build the minimal report for a run with no winning hypothesis."""
    evidence_table = _evidence_table(state, cited_order=[])
    summary = _no_fault_summary(state)
    appendix = _build_appendix(
        state,
        inconclusive=[],
        ruled_out=red_herrings,
        other_evidence_ids=[row.evidence_id for row in evidence_table],
    )
    markdown = _render_markdown(
        incident_id=None,
        summary=summary,
        root_cause=_NO_FAULT_HYPOTHESIS,
        timeline=[],
        evidence_table=evidence_table,
        appendix=appendix,
        recommended=None,
        rejected=[],
        proposed_action_review=state.proposed_action_review,
        customer_impact_summary="No customer impact identified.",
    )
    return RCAReport(
        incident_id=None,
        summary=summary,
        root_cause=_NO_FAULT_HYPOTHESIS,
        propagation_timeline=[],
        evidence_table=evidence_table,
        red_herrings=red_herrings,
        appendix=appendix,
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
    Step 2: one structured-output call for the narrative-only fields (the
        summary's headline/expected-outcome/prevention bullets, customer
        impact) -- no LLM call makes the timeline.
    Step 3: validate every summary evidence bullet's cited evidence_ids
        against `state.evidence`.
    Step 4: project the ordinal-numbered evidence table, the deterministic
        propagation timeline, the appendix, and the recommended/rejected
        actions purely from state.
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
    inconclusive = winning[1:]
    recommended, rejected = _recommended_and_rejected(state)
    cited_order = _cited_evidence_order(root_cause, state.discriminator_scorecard)

    prompt = (
        f"{_SYSTEM_PROMPT}\n\n---\n\n"
        "Write the prose sections of a story-first RCA report. The root cause, the "
        "recommended action, and every number are ALREADY decided by code -- you "
        "only write plain-English narrative:\n"
        "1. root_cause.headline: one sentence naming the root cause (no confidence "
        "number -- that is added separately).\n"
        "2. root_cause.evidence_bullets: exactly 3 short bullets (see 'Choosing the 3 "
        "evidence bullets' above), each with numbers and units, each citing 1+ "
        "evidence_ids from the list below (embed the exact evidence_id string in "
        "`text` so it renders as a citation chip, AND list it in `evidence_ids`) -- "
        "never invent an evidence_id.\n"
        "3. resolve_now.expected_outcome: one short sentence on what the recommended "
        "action should achieve -- describe it factually, do not re-justify it.\n"
        "4. future_prevention.bullets: 3-4 short, GENERAL prevention bullets drawn "
        "from the evidence and reasoning given (e.g. check vendor known issues before "
        "a rollout, pilot under peak load not only low load, add a headroom check "
        "before steering traffic, alert on a precursor signal) -- general reasoning "
        "only, never a specific id/date/incident name.\n"
        "Keep each block under 70 words.\n\n"
        f"Hypotheses:\n{_render_findings_and_hypotheses(state)}\n\n"
        f"Recommended action: "
        f"{recommended.action_name if recommended else 'none eligible'}"
        f"{f' (verification: {recommended.verification})' if recommended else ''}\n\n"
        f"Evidence_ids you may cite: {cited_order or sorted(state.evidence)}"
    )
    draft = invoke_structured_tracked(
        get_chat_model(), RCAReportDraft, prompt, "report_writer", usage
    )
    summary = _build_summary(
        draft, root_cause, recommended, state.evidence, state.action_assessments
    )

    evidence_table = _evidence_table(state, cited_order)
    timeline = validate_timeline_entries(
        build_timeline(state.evidence, state.findings, cited_order), state.evidence
    )
    appendix = _build_appendix(
        state,
        inconclusive=inconclusive,
        ruled_out=red_herrings,
        other_evidence_ids=[row.evidence_id for row in evidence_table if row.importance == "other"],
    )

    markdown = _render_markdown(
        incident_id=state.request.incident.incident_id if state.request.incident else None,
        summary=summary,
        root_cause=root_cause,
        timeline=timeline,
        evidence_table=evidence_table,
        appendix=appendix,
        recommended=recommended,
        rejected=rejected,
        proposed_action_review=state.proposed_action_review,
        customer_impact_summary=draft.customer_impact_summary,
    )

    report = RCAReport(
        incident_id=state.request.incident.incident_id if state.request.incident else None,
        summary=summary,
        root_cause=root_cause,
        propagation_timeline=timeline,
        evidence_table=evidence_table,
        red_herrings=red_herrings,
        appendix=appendix,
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
