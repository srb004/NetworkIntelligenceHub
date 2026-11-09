"""Tests for nih.agents.validators: the citation validator (principle #1)."""

from __future__ import annotations

from datetime import datetime

from nih.agents.state import Finding, Hypothesis
from nih.agents.validators import drop_uncited_claims, validate_citations
from nih.tools.evidence import Evidence

AS_OF = datetime(2026, 10, 30, 19, 15)


def _evidence(evidence_id: str) -> Evidence:
    return Evidence(
        evidence_id=evidence_id,
        tool_name="t",
        title="t",
        summary="s",
        rows=[],
        row_count=0,
        columns=[],
        source_tables=[],
        as_of=AS_OF,
        generated_at=AS_OF,
    )


KNOWN = {"e1": _evidence("e1"), "e2": _evidence("e2")}


def _finding(evidence_ids: list[str]) -> Finding:
    return Finding(
        finding_id="f1",
        agent_name="transport_agent",
        claim="claim",
        evidence_ids=evidence_ids,
        direction="supports",
        subject="subject",
        confidence=0.5,
    )


def _hypothesis(supporting: list[str], contradicting: list[str] | None = None) -> Hypothesis:
    return Hypothesis(
        hypothesis_id="h1",
        l1_domain="Transport",
        l2_subdomain="Router software",
        l3_failure_mode="Software defect - QoS/queuing",
        root_cause_object="CSR-OS 7.5.0",
        confidence=0.9,
        supporting_evidence_ids=supporting,
        contradicting_evidence_ids=contradicting or [],
        narrative="narrative",
    )


def test_validate_citations_filters_unknown_ids() -> None:
    assert validate_citations(["e1", "bogus", "e2"], KNOWN) == ["e1", "e2"]


def test_drop_uncited_claims_drops_finding_with_no_known_evidence() -> None:
    assert drop_uncited_claims([_finding(["bogus"])], KNOWN) == []


def test_drop_uncited_claims_trims_a_partial_match() -> None:
    [kept] = drop_uncited_claims([_finding(["e1", "bogus"])], KNOWN)

    assert kept.evidence_ids == ["e1"]


def test_drop_uncited_claims_keeps_a_fully_cited_finding_unchanged() -> None:
    finding = _finding(["e1", "e2"])

    [kept] = drop_uncited_claims([finding], KNOWN)

    assert kept.evidence_ids == ["e1", "e2"]


def test_drop_uncited_claims_handles_hypotheses_supporting_and_contradicting() -> None:
    hypothesis = _hypothesis(supporting=["e1", "bogus"], contradicting=["e2"])

    [kept] = drop_uncited_claims([hypothesis], KNOWN)

    assert kept.supporting_evidence_ids == ["e1"]
    assert kept.contradicting_evidence_ids == ["e2"]


def test_drop_uncited_claims_drops_hypothesis_with_zero_resolvable_evidence() -> None:
    hypothesis = _hypothesis(supporting=["bogus1"], contradicting=["bogus2"])

    assert drop_uncited_claims([hypothesis], KNOWN) == []
