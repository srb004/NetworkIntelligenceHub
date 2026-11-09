"""Tests for nih.agents.nodes.action_arbiter: deterministic eligibility, LLM narrates only.

`rank_actions`/`get_ring_members` are monkeypatched with scripted outcomes so
this test exercises the arbiter's own selection/rejection logic without a
real data backend -- `nih.tools.actions.rank_actions` itself is already
covered by `test_tools_actions.py`/`test_actions_integration.py`.
"""

from __future__ import annotations

from datetime import datetime
from typing import cast

import pytest

from nih.agents.nodes.action_arbiter import ActionNarration, action_arbiter, pick_recommendation
from nih.agents.state import Hypothesis, IncidentRef, InvestigationState, RequestContext
from nih.tools.actions import ActionAssessment, ActionTargets, PreconditionCheck
from nih.tools.evidence import ToolResult

AS_OF = datetime(2026, 10, 30, 19, 15)

_SOFTWARE_DEFECT_L3 = "Software defect - QoS/queuing"
_CONGESTION_L3 = "Unplanned congestion"


def _assessment(
    action_id: str,
    *,
    eligible: bool,
    risk_tier: int,
    failed_checks: list[PreconditionCheck] | None = None,
) -> ActionAssessment:
    return ActionAssessment(
        action_id=action_id,
        action_name=action_id.replace("-", " "),
        eligible=eligible,
        checks=failed_checks or [],
        failed_checks=failed_checks or [],
        risk_tier=risk_tier,
        approval_required="Transport engineer sign-off",
        blast_radius_limit="<= 12 CSRs",
        verification="verify",
        rollback="rollback",
    )


def _fake_rank_actions(
    root_cause_l3: str, _targets: ActionTargets, _as_of: datetime, backend: object | None = None
) -> list[ActionAssessment]:
    del backend
    if root_cause_l3 == _SOFTWARE_DEFECT_L3:
        return [
            _assessment("ACT-MONITOR-01", eligible=True, risk_tier=0),
            _assessment("ACT-CSR-QOS-01", eligible=True, risk_tier=3),
            _assessment("ACT-CSR-RB-01", eligible=True, risk_tier=3),
        ]
    if root_cause_l3 == _CONGESTION_L3:
        failed = [
            PreconditionCheck(
                name="target_neighbours_prb_below_threshold",
                rule_text="Target neighbours PRB < 70%",
                observed_value=96.5,
                threshold=70.0,
                passed=False,
            )
        ]
        return [
            _assessment("ACT-STEER-01", eligible=False, risk_tier=2, failed_checks=failed),
            _assessment("ACT-MONITOR-01", eligible=True, risk_tier=0),
        ]
    return []


def _hypotheses() -> list[Hypothesis]:
    return [
        Hypothesis(
            hypothesis_id="h-winning",
            l1_domain="Transport",
            l2_subdomain="Router software",
            l3_failure_mode=_SOFTWARE_DEFECT_L3,
            root_cause_object="CSR-OS 7.5.0 / CHG-1027-014",
            confidence=0.85,
            narrative="R3 CSRs show loss at high util while R4 does not under the same load.",
            dismissed=False,
        ),
        Hypothesis(
            hypothesis_id="h-dismissed-congestion",
            l1_domain="RAN",
            l2_subdomain="Capacity",
            l3_failure_mode=_CONGESTION_L3,
            root_cause_object="high PRB alone",
            confidence=0.2,
            narrative="High PRB utilisation alone, without the ring-vs-ring divergence.",
            dismissed=True,
            dismissed_reason="R4 carries the same load with no loss; not a capacity problem.",
        ),
    ]


def _state() -> InvestigationState:
    return InvestigationState(
        request=RequestContext(
            question="why is R3 degrading?",
            as_of=AS_OF,
            incident=IncidentRef(ring_id="R3", site_ids=["MKC021"], scope="ring"),
        ),
        hypotheses=_hypotheses(),
    )


def test_pick_recommendation_prefers_eligible_non_monitor_action() -> None:
    assessments = [
        _assessment("ACT-MONITOR-01", eligible=True, risk_tier=0),
        _assessment("ACT-CSR-QOS-01", eligible=True, risk_tier=3),
    ]

    chosen = pick_recommendation(assessments)

    assert chosen is not None
    assert chosen.action_id == "ACT-CSR-QOS-01"


def test_pick_recommendation_falls_back_to_monitor_when_nothing_else_eligible() -> None:
    assessments = [
        _assessment("ACT-STEER-01", eligible=False, risk_tier=2),
        _assessment("ACT-MONITOR-01", eligible=True, risk_tier=0),
    ]

    chosen = pick_recommendation(assessments)

    assert chosen is not None
    assert chosen.action_id == "ACT-MONITOR-01"


def test_pick_recommendation_returns_none_when_nothing_is_eligible() -> None:
    assessments = [_assessment("ACT-STEER-01", eligible=False, risk_tier=2)]

    assert pick_recommendation(assessments) is None


def test_action_arbiter_never_recommends_an_ineligible_action(
    monkeypatch: pytest.MonkeyPatch, scripted_chat_model: type
) -> None:
    monkeypatch.setattr("nih.agents.nodes.action_arbiter.rank_actions", _fake_rank_actions)
    monkeypatch.setattr(
        "nih.agents.nodes.action_arbiter.get_ring_members",
        lambda ring_id, as_of, backend=None: ToolResult(evidence=[]),
    )
    model = scripted_chat_model(
        structured_responses=[ActionNarration(rationale="Rolling back is the safe fix here.")]
    )
    monkeypatch.setattr(
        "nih.agents.nodes.action_arbiter.get_chat_model", lambda settings=None: model
    )

    result = action_arbiter(_state())

    assessments = cast(list[ActionAssessment], result["action_assessments"])
    assessments_by_id = {a.action_id: a for a in assessments}
    recommended_id = cast(str, result["recommended_action_id"])

    # The hero's expected recommendation: a real remediation, not the always-
    # eligible monitor-only fallback.
    assert recommended_id in {"ACT-CSR-QOS-01", "ACT-CSR-RB-01"}
    assert assessments_by_id[recommended_id].eligible is True

    # The "obvious" fix from the dismissed alternative hypothesis is present
    # (so the report can show it rejected) but never recommended.
    assert "ACT-STEER-01" in assessments_by_id
    assert assessments_by_id["ACT-STEER-01"].eligible is False
    assert recommended_id != "ACT-STEER-01"

    assert result["action_rationale"] == "Rolling back is the safe fix here."


def test_action_arbiter_with_no_winning_hypothesis_assesses_nothing() -> None:
    state = InvestigationState(
        request=RequestContext(question="q", as_of=AS_OF, incident=IncidentRef(ring_id="R3")),
        hypotheses=[],
    )

    result = action_arbiter(state)

    assert result["action_assessments"] == []
    assert result.get("recommended_action_id") is None
