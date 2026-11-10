"""Tests for nih.agents.nodes.report_writer's pure, deterministic helpers.

No LLM/data backend -- builds synthetic `Hypothesis`/`Evidence`/
`DiscriminatorResult` fixtures directly.
"""

from __future__ import annotations

from datetime import datetime

from nih.agents.discriminators import DiscriminatorCheck, DiscriminatorResult
from nih.agents.nodes.report_writer import _cited_evidence_order, _evidence_table
from nih.agents.state import Hypothesis, InvestigationState, RequestContext
from nih.tools.evidence import Evidence

AS_OF = datetime(2026, 10, 30, 19, 15)


def _hypothesis(l3: str, supporting: list[str] | None = None) -> Hypothesis:
    return Hypothesis(
        hypothesis_id="h1",
        l1_domain="Transport",
        l2_subdomain="Router software",
        l3_failure_mode=l3,
        root_cause_object="obj",
        confidence=0.9,
        supporting_evidence_ids=supporting or [],
        narrative="n",
    )


def _ev(evidence_id: str) -> Evidence:
    return Evidence(
        evidence_id=evidence_id,
        tool_name="get_recent_changes",
        title="t",
        summary="s",
        rows=[],
        row_count=0,
        columns=[],
        source_tables=[],
        as_of=AS_OF,
        generated_at=AS_OF,
    )


def test_cited_evidence_order_folds_in_winning_l3_discriminator_evidence() -> None:
    """Regression: the evidence/timeline citation set must include the
    winning L3's own discriminator-proof evidence, even when the ranker's
    own supporting_evidence_ids list happens to omit it."""
    root_cause = _hypothesis("Software defect - QoS/queuing", supporting=["kb"])
    scorecard = [
        DiscriminatorResult(
            l3_failure_mode="Software defect - QoS/queuing",
            verdict="supports",
            checks=[
                DiscriminatorCheck(
                    name="preceding_software_change",
                    passed=True,
                    detail="d",
                    evidence_ids=["chg", "sw"],
                )
            ],
        ),
        DiscriminatorResult(
            l3_failure_mode="Unrelated cause",
            verdict="unknown",
            checks=[
                DiscriminatorCheck(name="x", passed=None, detail="d", evidence_ids=["unrelated"])
            ],
        ),
    ]

    order = _cited_evidence_order(root_cause, scorecard)

    assert order == ["kb", "chg", "sw"]


def test_cited_evidence_order_dedupes_across_both_sources() -> None:
    root_cause = _hypothesis("Software defect - QoS/queuing", supporting=["chg"])
    scorecard = [
        DiscriminatorResult(
            l3_failure_mode="Software defect - QoS/queuing",
            verdict="supports",
            checks=[
                DiscriminatorCheck(
                    name="preceding_software_change", passed=True, detail="d", evidence_ids=["chg"]
                )
            ],
        )
    ]

    order = _cited_evidence_order(root_cause, scorecard)

    assert order == ["chg"]


def test_cited_evidence_order_handles_no_matching_scorecard_entry() -> None:
    root_cause = _hypothesis("No trouble found", supporting=["a"])

    order = _cited_evidence_order(root_cause, [])

    assert order == ["a"]


def test_evidence_table_assigns_stable_ordinals_cited_first() -> None:
    state = InvestigationState(
        request=RequestContext(question="q", as_of=AS_OF),
        evidence={"other": _ev("other"), "a": _ev("a"), "b": _ev("b")},
    )

    rows = _evidence_table(state, cited_order=["a", "b"])

    by_id = {row.evidence_id: row for row in rows}
    assert by_id["a"].ordinal == 1
    assert by_id["a"].importance == "cited"
    assert by_id["b"].ordinal == 2
    assert by_id["b"].importance == "cited"
    assert by_id["other"].ordinal == 3
    assert by_id["other"].importance == "other"
