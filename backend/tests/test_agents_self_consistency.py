"""Tests for nih.agents.nodes.hypothesis_ranker's majority-vote self-consistency logic."""

from __future__ import annotations

from nih.agents.discriminators import DiscriminatorCheck, DiscriminatorResult
from nih.agents.nodes.hypothesis_ranker import HypothesisRankerOutput, majority_vote
from nih.agents.state import Hypothesis


def _hypothesis(l3: str, confidence: float = 0.8, dismissed: bool = False) -> Hypothesis:
    return Hypothesis(
        hypothesis_id=f"h-{l3}",
        l1_domain="Transport",
        l2_subdomain="x",
        l3_failure_mode=l3,
        root_cause_object="obj",
        confidence=confidence,
        narrative="n",
        dismissed=dismissed,
    )


def _vote(l3: str, confidence: float = 0.8) -> HypothesisRankerOutput:
    return HypothesisRankerOutput(hypotheses=[_hypothesis(l3, confidence)])


def _discriminator(l3: str, verdict: str, passed_count: int) -> DiscriminatorResult:
    checks = [
        DiscriminatorCheck(name=f"c{i}", passed=(i < passed_count), detail="d")
        for i in range(max(passed_count, 1))
    ]
    return DiscriminatorResult(l3_failure_mode=l3, checks=checks, verdict=verdict)  # type: ignore[arg-type]


def test_unanimous_vote_wins_with_agreement_1() -> None:
    outputs = [_vote("Software defect - QoS/queuing") for _ in range(3)]

    winning_l3, agreement, merged = majority_vote(outputs, [])

    assert winning_l3 == "Software defect - QoS/queuing"
    assert agreement == 1.0
    assert merged[0].l3_failure_mode == winning_l3
    assert merged[0].dismissed is False


def test_majority_vote_wins_over_minority() -> None:
    outputs = [
        _vote("Software defect - QoS/queuing"),
        _vote("Software defect - QoS/queuing"),
        _vote("Degraded optic / CRC errors"),
    ]

    winning_l3, agreement, _merged = majority_vote(outputs, [])

    assert winning_l3 == "Software defect - QoS/queuing"
    assert agreement == 2 / 3


def test_tie_is_broken_by_discriminator_agreement() -> None:
    outputs = [
        _vote("Software defect - QoS/queuing"),
        _vote("Degraded optic / CRC errors"),
    ]
    discriminators = [
        _discriminator("Software defect - QoS/queuing", "supports", passed_count=3),
        _discriminator("Degraded optic / CRC errors", "contradicts", passed_count=0),
    ]

    winning_l3, _agreement, _merged = majority_vote(outputs, discriminators)

    assert winning_l3 == "Software defect - QoS/queuing"


def test_merged_hypotheses_keep_highest_confidence_per_l3() -> None:
    outputs = [
        _vote("Software defect - QoS/queuing", confidence=0.6),
        _vote("Software defect - QoS/queuing", confidence=0.9),
    ]

    _winning_l3, _agreement, merged = majority_vote(outputs, [])

    assert len(merged) == 1
    assert merged[0].confidence == 0.9


def test_no_non_dismissed_hypothesis_in_any_vote_returns_empty_winner() -> None:
    outputs = [HypothesisRankerOutput(hypotheses=[_hypothesis("X", dismissed=True)])]

    winning_l3, agreement, merged = majority_vote(outputs, [])

    assert winning_l3 == ""
    assert agreement == 0.0
    assert len(merged) == 1
