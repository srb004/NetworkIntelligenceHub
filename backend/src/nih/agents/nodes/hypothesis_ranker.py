"""Hypothesis ranker ("evidence judge") node: rank root-cause candidates, dismiss red herrings.

Where this sits in the flow:
    nih.agents.nodes.{ran_agent,...,knowledge_agent} (fan-in) -> [this node]
    -> nih.agents.nodes.action_arbiter.

Role:
    Merge every specialist's cited `Finding`s into one or more ranked
    `Hypothesis` candidates, explicitly testing and dismissing plausible
    alternatives (red herrings) with a stated reason. To stabilize this
    judgment call (M5-B), the ranker is run `RANKER_SELF_CONSISTENCY_K` times
    in parallel and the majority-voted L3 wins, tie-broken by a deterministic
    discriminator scorecard computed from the evidence itself; every
    hypothesis's cited evidence is then validated against the run's evidence
    store before being written to state.

Reads from state:
    `findings`, `evidence`, `triage` (the supervisor's taxonomy guess, for
    context only).

Writes to state:
    `hypotheses`, `discriminator_scorecard`, `ranker_agreement_ratio`,
    `trace`, `usage`.

Allowed tools:
    None -- this node reasons only over `state.findings`/`state.evidence`
    already gathered by the specialists (plus the deterministic
    `nih.agents.discriminators` scorecard computed from that same evidence);
    it never calls `nih.tools` itself.

Must NOT:
    Let an un-cited claim survive: every `Hypothesis`'s
    `supporting_evidence_ids`/`contradicting_evidence_ids` is validated
    against `state.evidence` via `nih.agents.validators` before being
    written to state. Must not let the discriminator scorecard's verdicts be
    overridden silently -- it is shown to the ranker as context, and used
    verbatim to break self-consistency ties, never edited.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from pydantic import BaseModel, Field

from nih.agents.discriminators import (
    DiscriminatorResult,
    discriminator_markdown,
    run_discriminators,
)
from nih.agents.llm_usage import invoke_structured_tracked
from nih.agents.state import Hypothesis, InvestigationState, TraceEvent, UsageRecord
from nih.agents.taxonomy import load_taxonomy, taxonomy_markdown
from nih.agents.trace import append_trace
from nih.agents.validators import drop_uncited_claims
from nih.config.constants import RANKER_SELF_CONSISTENCY_K
from nih.config.settings import get_settings
from nih.llm.factory import get_chat_model


class HypothesisRankerOutput(BaseModel):
    """Structured-output schema for one of the ranker's self-consistency votes."""

    hypotheses: list[Hypothesis] = Field(default_factory=list)


def _render_findings(state: InvestigationState) -> str:
    """Render every specialist's findings as a flat, citable list for the prompt."""
    if not state.findings:
        return "(no findings were gathered this run)"
    lines = []
    for f in state.findings:
        lines.append(
            f"- [{f.agent_name}] ({f.direction}, confidence={f.confidence:.2f}) "
            f"re '{f.subject}': {f.claim} -- evidence_ids={f.evidence_ids}"
        )
    return "\n".join(lines)


def _merge_hypotheses(outputs: list[HypothesisRankerOutput]) -> list[Hypothesis]:
    """Union every distinct hypothesis across the k votes, deduped by L3.

    Keeps the highest-confidence instance of each L3 seen across every vote,
    sorted by confidence descending.
    """
    best: dict[str, Hypothesis] = {}
    for output in outputs:
        for h in output.hypotheses:
            existing = best.get(h.l3_failure_mode)
            if existing is None or h.confidence > existing.confidence:
                best[h.l3_failure_mode] = h
    return sorted(best.values(), key=lambda h: h.confidence, reverse=True)


def _discriminator_tiebreak_score(
    l3: str, discriminators: list[DiscriminatorResult]
) -> tuple[int, int]:
    """`(supports_flag, passed_check_count)` for `l3` -- higher is a stronger tie-break."""
    match = next((d for d in discriminators if d.l3_failure_mode == l3), None)
    if match is None:
        return (0, 0)
    supports = 1 if match.verdict == "supports" else 0
    passed = sum(1 for c in match.checks if c.passed)
    return (supports, passed)


def majority_vote(
    outputs: list[HypothesisRankerOutput], discriminators: list[DiscriminatorResult]
) -> tuple[str, float, list[Hypothesis]]:
    """Pick the L3 the most self-consistency votes agree on, tie-broken by discriminators.

    Args:
        outputs: One `HypothesisRankerOutput` per self-consistency vote.
        discriminators: The deterministic scorecard (`run_discriminators`),
            used only to break a tied vote -- never to invent a winner no
            vote actually proposed.

    Returns:
        `(winning_l3, agreement_ratio, merged_hypotheses)` -- `merged_hypotheses`
        unions every hypothesis seen across every vote (deduped by L3,
        highest-confidence kept), reordered so the winning L3 is first and
        not dismissed. `winning_l3` is `""` and `agreement_ratio` is `0.0` if
        no vote produced any non-dismissed hypothesis at all.
    """
    merged = _merge_hypotheses(outputs)

    votes = []
    for output in outputs:
        top = next((h for h in output.hypotheses if not h.dismissed), None)
        if top is not None:
            votes.append(top.l3_failure_mode)
    if not votes:
        return "", 0.0, merged

    counts: dict[str, int] = {}
    for l3 in votes:
        counts[l3] = counts.get(l3, 0) + 1
    max_votes = max(counts.values())
    tied = sorted(l3 for l3, count in counts.items() if count == max_votes)
    tied.sort(key=lambda l3: _discriminator_tiebreak_score(l3, discriminators), reverse=True)
    winning_l3 = tied[0]
    agreement_ratio = max_votes / len(outputs)

    winner: Hypothesis | None = None
    rest: list[Hypothesis] = []
    for h in merged:
        if winner is None and h.l3_failure_mode == winning_l3:
            winner = h.model_copy(update={"dismissed": False, "dismissed_reason": None})
        else:
            rest.append(h)
    reordered = [winner, *rest] if winner is not None else merged
    return winning_l3, agreement_ratio, reordered


def _build_prompt(state: InvestigationState, scorecard: list[DiscriminatorResult]) -> str:
    """Build the ranker's structured-output prompt -- findings, taxonomy, and discriminators."""
    taxonomy_guess = (
        f"{state.triage.l1_domain}/{state.triage.l2_subdomain}/{state.triage.l3_failure_mode_guess}"
        if state.triage
        else "(none)"
    )
    taxonomy = load_taxonomy()
    return (
        "You are the RCA hypothesis ranker. Merge the findings below into one or "
        "more ranked root-cause Hypotheses. Set l1_domain/l2_subdomain/l3_failure_mode "
        "on EVERY hypothesis (including dismissed ones) to an exact row from the "
        "taxonomy table given -- never invent a row or paraphrase it. Explicitly test "
        "plausible alternatives (e.g. 'this looks like capacity/congestion') and mark "
        "any you dismiss (`dismissed=true`) with a `dismissed_reason` citing the "
        "findings that contradict them -- produce one dismissed-alternative entry for "
        "every external factor (weather, power, high-PRB-alone) a specialist reported "
        "evidence on, even if that specialist's own finding was merely neutral, not "
        "contradicting -- your job is to make the dismissal explicit and cited. Red "
        "herrings matter as much as the winning hypothesis, and the action arbiter will "
        "still check what action each dismissed alternative would have implied. Every "
        "evidence_id you cite MUST appear in the findings below -- never invent one.\n\n"
        "A deterministic discriminator checklist is given below for reference -- it is "
        "computed from the same evidence you have, not an answer key. Your reasoning "
        "should be consistent with it (weight a 'supports' discriminator for a cause "
        "above a 'contradicts' one), but you still decide the final ranking.\n\n"
        f"Supervisor's taxonomy guess: {taxonomy_guess}\n\n"
        f"Taxonomy:\n{taxonomy_markdown(taxonomy)}\n\n"
        f"Discriminator checklist:\n{discriminator_markdown(scorecard)}\n\n"
        f"Findings:\n{_render_findings(state)}"
    )


def _run_one_vote(
    prompt: str, reasoning_effort: str | None
) -> tuple[HypothesisRankerOutput, UsageRecord]:
    """Run one self-consistency vote with its own fresh model instance (thread-safe)."""
    model = get_chat_model(reasoning_effort=reasoning_effort)
    local_usage: list[UsageRecord] = []
    result = invoke_structured_tracked(
        model, HypothesisRankerOutput, prompt, "hypothesis_ranker", local_usage
    )
    return result, local_usage[0]


def hypothesis_ranker(state: InvestigationState) -> dict[str, object]:
    """Rank root-cause hypotheses from every specialist's findings, by self-consistency vote.

    Args:
        state: The current `InvestigationState`.

    Returns:
        A partial-state update: `hypotheses` (ranked, citation-validated),
        `discriminator_scorecard`, `ranker_agreement_ratio`, `trace`, `usage`.
    """
    trace: list[TraceEvent] = []
    usage: list[UsageRecord] = []
    append_trace(
        trace,
        TraceEvent(ts=datetime.now(), node="hypothesis_ranker", kind="started", message="ranking"),
    )

    if not state.findings:
        append_trace(
            trace,
            TraceEvent(
                ts=datetime.now(),
                node="hypothesis_ranker",
                kind="completed",
                message="no findings to rank",
            ),
        )
        return {"hypotheses": [], "trace": trace, "usage": usage}

    scorecard = run_discriminators(state.evidence)
    prompt = _build_prompt(state, scorecard)

    reasoning_effort = get_settings().ranker_reasoning_effort
    k = RANKER_SELF_CONSISTENCY_K
    with ThreadPoolExecutor(max_workers=k) as executor:
        results = list(executor.map(lambda _: _run_one_vote(prompt, reasoning_effort), range(k)))
    outputs = [r[0] for r in results]
    usage.extend(r[1] for r in results)

    winning_l3, agreement_ratio, merged = majority_vote(outputs, scorecard)
    append_trace(
        trace,
        TraceEvent(
            ts=datetime.now(),
            node="hypothesis_ranker",
            kind="decision",
            message=f"self-consistency: {round(agreement_ratio * k)}/{k} votes agree on "
            f"{winning_l3 or '(no winner)'}",
        ),
    )

    validated = drop_uncited_claims(merged, state.evidence)

    append_trace(
        trace,
        TraceEvent(
            ts=datetime.now(),
            node="hypothesis_ranker",
            kind="completed",
            message=f"{len(validated)} hypothesis/es ranked "
            f"({len(merged) - len(validated)} dropped for uncited evidence)",
        ),
    )
    return {
        "hypotheses": validated,
        "discriminator_scorecard": scorecard,
        "ranker_agreement_ratio": agreement_ratio,
        "trace": trace,
        "usage": usage,
    }
