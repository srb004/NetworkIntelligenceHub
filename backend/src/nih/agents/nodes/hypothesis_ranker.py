"""Hypothesis ranker ("evidence judge") node: rank root-cause candidates, dismiss red herrings.

Where this sits in the flow:
    nih.agents.nodes.{ran_agent,...,knowledge_agent} (fan-in) -> [this node]
    -> nih.agents.nodes.action_arbiter.

Role:
    Merge every specialist's cited `Finding`s into one or more ranked
    `Hypothesis` candidates, explicitly testing and dismissing plausible
    alternatives (red herrings) with a stated reason, then drop/trim any
    hypothesis whose cited evidence doesn't actually exist in the run's
    evidence store.

Reads from state:
    `findings`, `evidence`, `triage` (the supervisor's taxonomy guess, for
    context only).

Writes to state:
    `hypotheses`, `trace`.

Allowed tools:
    None -- this node reasons only over `state.findings`/`state.evidence`
    already gathered by the specialists; it never calls `nih.tools` itself.

Must NOT:
    Let an un-cited claim survive: every `Hypothesis`'s
    `supporting_evidence_ids`/`contradicting_evidence_ids` is validated
    against `state.evidence` via `nih.agents.validators` before being
    written to state.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field

from nih.agents.state import Hypothesis, InvestigationState, TraceEvent
from nih.agents.taxonomy import load_taxonomy, taxonomy_markdown
from nih.agents.trace import append_trace
from nih.agents.validators import drop_uncited_claims
from nih.llm.factory import get_chat_model


class HypothesisRankerOutput(BaseModel):
    """Structured-output schema for the hypothesis ranker's single LLM call."""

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


def hypothesis_ranker(state: InvestigationState) -> dict[str, object]:
    """Rank root-cause hypotheses from every specialist's findings.

    Args:
        state: The current `InvestigationState`.

    Returns:
        A partial-state update: `hypotheses` (ranked, citation-validated),
        `trace`.
    """
    trace: list[TraceEvent] = []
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
        return {"hypotheses": [], "trace": trace}

    taxonomy_guess = (
        f"{state.triage.l1_domain}/{state.triage.l2_subdomain}/{state.triage.l3_failure_mode_guess}"
        if state.triage
        else "(none)"
    )
    taxonomy = load_taxonomy()
    model = get_chat_model().with_structured_output(HypothesisRankerOutput)
    prompt = (
        "You are the RCA hypothesis ranker. Merge the findings below into one or "
        "more ranked root-cause Hypotheses. Set l1_domain/l2_subdomain/l3_failure_mode "
        "on EVERY hypothesis (including dismissed ones) to an exact row from the "
        "taxonomy table given -- never invent a row or paraphrase it. Explicitly test "
        "plausible alternatives (e.g. 'this looks like capacity/congestion') and mark "
        "any you dismiss (`dismissed=true`) with a `dismissed_reason` citing the "
        "findings that contradict them -- red herrings matter as much as the winning "
        "hypothesis, and the action arbiter will still check what action the "
        "dismissed alternative would have implied. Every evidence_id you cite MUST "
        "appear in the findings below -- never invent one.\n\n"
        f"Supervisor's taxonomy guess: {taxonomy_guess}\n\n"
        f"Taxonomy:\n{taxonomy_markdown(taxonomy)}\n\n"
        f"Findings:\n{_render_findings(state)}"
    )
    result = model.invoke(prompt)
    assert isinstance(result, HypothesisRankerOutput)

    validated = drop_uncited_claims(result.hypotheses, state.evidence)
    ranked = sorted(validated, key=lambda h: h.confidence, reverse=True)

    append_trace(
        trace,
        TraceEvent(
            ts=datetime.now(),
            node="hypothesis_ranker",
            kind="completed",
            message=f"{len(ranked)} hypothesis/es ranked "
            f"({len(result.hypotheses) - len(ranked)} dropped for uncited evidence)",
        ),
    )
    return {"hypotheses": ranked, "trace": trace}
