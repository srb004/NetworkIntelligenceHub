"""Tests for nih.agents.nodes.action_arbiter: deterministic eligibility, LLM narrates only.

`rank_actions`/`get_ring_members`/`get_backend` are monkeypatched with scripted
outcomes so this test exercises the arbiter's own selection/rejection logic
without a real data backend -- `nih.tools.actions.rank_actions` itself is
already covered by `test_tools_actions.py`/`test_actions_integration.py`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal, cast

import pandas as pd
import pytest

from nih.agents.nodes.action_arbiter import ActionNarration, action_arbiter, pick_recommendation
from nih.agents.state import (
    DispatchDecision,
    Hypothesis,
    IncidentRef,
    InvestigationState,
    RequestContext,
)
from nih.tools.actions import ActionAssessment, ActionTargets, PreconditionCheck
from nih.tools.evidence import ToolResult

AS_OF = datetime(2026, 10, 30, 19, 15)

_SOFTWARE_DEFECT_L3 = "Software defect - QoS/queuing"
_CONGESTION_L3 = "Unplanned congestion"


class _FakeBackend:
    """A minimal `DataBackend` double so `_resolve_cells_for_sites` never hits a real DB."""

    def table(self, name: str) -> str:
        return name

    def query(self, sql: str, params: dict[str, object] | None = None) -> pd.DataFrame:
        del sql, params
        return pd.DataFrame(columns=["cell_id"])


@pytest.fixture(autouse=True)
def _fake_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("nih.agents.nodes.action_arbiter.get_backend", lambda: _FakeBackend())
    monkeypatch.setattr(
        "nih.agents.nodes.action_arbiter.get_ring_members",
        lambda ring_id, as_of, backend=None: ToolResult(evidence=[]),
    )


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


def _hypotheses(winning_confidence: float = 0.85) -> list[Hypothesis]:
    return [
        Hypothesis(
            hypothesis_id="h-winning",
            l1_domain="Transport",
            l2_subdomain="Router software",
            l3_failure_mode=_SOFTWARE_DEFECT_L3,
            root_cause_object="a software build rollout",
            confidence=winning_confidence,
            narrative="The affected ring shows loss at high util while a peer ring does not.",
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
            dismissed_reason="A peer ring carries the same load with no loss; not capacity.",
        ),
    ]


def _state(
    severity: Literal["warning", "critical"] | None = "critical",
    winning_confidence: float = 0.85,
    proposed_action_id: str | None = None,
) -> InvestigationState:
    triage = (
        DispatchDecision(
            agents_to_dispatch=[], reasoning="r", proposed_action_id=proposed_action_id
        )
        if proposed_action_id is not None
        else None
    )
    return InvestigationState(
        request=RequestContext(
            question="why is the ring degrading?",
            as_of=AS_OF,
            incident=IncidentRef(ring_id="A", site_ids=["SITE1"], scope="ring", severity=severity),
        ),
        triage=triage,
        hypotheses=_hypotheses(winning_confidence),
    )


def _scripted_model(
    scripted_chat_model: type, rationale: str = "Rolling back is the safe fix."
) -> object:
    model = scripted_chat_model(structured_responses=[ActionNarration(rationale=rationale)])
    return model


def test_pick_recommendation_prefers_eligible_non_monitor_action_on_strong_signal() -> None:
    assessments = [
        _assessment("ACT-MONITOR-01", eligible=True, risk_tier=0),
        _assessment("ACT-CSR-QOS-01", eligible=True, risk_tier=3),
    ]

    chosen = pick_recommendation(
        assessments, incident_severity="critical", hypothesis_confidence=0.9
    )

    assert chosen is not None
    assert chosen.action_id == "ACT-CSR-QOS-01"


def test_pick_recommendation_falls_back_to_monitor_on_weak_signal() -> None:
    assessments = [
        _assessment("ACT-MONITOR-01", eligible=True, risk_tier=0),
        _assessment("ACT-CSR-QOS-01", eligible=True, risk_tier=3),
    ]

    chosen = pick_recommendation(
        assessments, incident_severity="warning", hypothesis_confidence=0.3
    )

    assert chosen is not None
    assert chosen.action_id == "ACT-MONITOR-01"


def test_pick_recommendation_falls_back_to_monitor_when_nothing_else_eligible() -> None:
    assessments = [
        _assessment("ACT-STEER-01", eligible=False, risk_tier=2),
        _assessment("ACT-MONITOR-01", eligible=True, risk_tier=0),
    ]

    chosen = pick_recommendation(
        assessments, incident_severity="critical", hypothesis_confidence=0.9
    )

    assert chosen is not None
    assert chosen.action_id == "ACT-MONITOR-01"


def test_pick_recommendation_returns_none_when_nothing_is_eligible() -> None:
    assessments = [_assessment("ACT-STEER-01", eligible=False, risk_tier=2)]

    assert (
        pick_recommendation(assessments, incident_severity="critical", hypothesis_confidence=0.9)
        is None
    )


def test_action_arbiter_never_recommends_an_ineligible_action(
    monkeypatch: pytest.MonkeyPatch, scripted_chat_model: type
) -> None:
    monkeypatch.setattr("nih.agents.nodes.action_arbiter.rank_actions", _fake_rank_actions)
    model = _scripted_model(scripted_chat_model)
    monkeypatch.setattr(
        "nih.agents.nodes.action_arbiter.get_chat_model", lambda settings=None: model
    )

    result = action_arbiter(_state())

    assessments = cast(list[ActionAssessment], result["action_assessments"])
    assessments_by_id = {a.action_id: a for a in assessments}
    recommended_id = cast(str, result["recommended_action_id"])

    # A real remediation, not the always-eligible monitor-only fallback,
    # since this state is a strong (critical, high-confidence) signal.
    assert recommended_id in {"ACT-CSR-QOS-01", "ACT-CSR-RB-01"}
    assert assessments_by_id[recommended_id].eligible is True

    # The "obvious" fix from the dismissed alternative hypothesis is present
    # (so the report can show it rejected) but never recommended.
    assert "ACT-STEER-01" in assessments_by_id
    assert assessments_by_id["ACT-STEER-01"].eligible is False
    assert recommended_id != "ACT-STEER-01"

    assert result["action_rationale"] == "Rolling back is the safe fix."
    assert len(cast("list[object]", result["usage"])) == 1


def test_action_arbiter_recommends_monitor_on_weak_precursor_signal(
    monkeypatch: pytest.MonkeyPatch, scripted_chat_model: type
) -> None:
    monkeypatch.setattr("nih.agents.nodes.action_arbiter.rank_actions", _fake_rank_actions)
    model = _scripted_model(scripted_chat_model, rationale="Monitor for now; flag the risk.")
    monkeypatch.setattr(
        "nih.agents.nodes.action_arbiter.get_chat_model", lambda settings=None: model
    )

    result = action_arbiter(_state(severity="warning", winning_confidence=0.3))

    assert result["recommended_action_id"] == "ACT-MONITOR-01"


def test_action_arbiter_reviews_a_proposed_action_independent_of_recommendation(
    monkeypatch: pytest.MonkeyPatch, scripted_chat_model: type
) -> None:
    monkeypatch.setattr("nih.agents.nodes.action_arbiter.rank_actions", _fake_rank_actions)
    model = _scripted_model(scripted_chat_model)
    monkeypatch.setattr(
        "nih.agents.nodes.action_arbiter.get_chat_model", lambda settings=None: model
    )
    monkeypatch.setattr(
        "nih.agents.nodes.action_arbiter.check_action",
        lambda action_id, targets, as_of, backend=None: _assessment(
            action_id, eligible=False, risk_tier=2
        ),
    )

    result = action_arbiter(_state(proposed_action_id="ACT-STEER-01"))

    review = cast(ActionAssessment, result["proposed_action_review"])
    assert review.action_id == "ACT-STEER-01"
    assert review.eligible is False


def test_action_arbiter_degrades_gracefully_for_an_unrecognized_proposed_action(
    monkeypatch: pytest.MonkeyPatch, scripted_chat_model: type
) -> None:
    monkeypatch.setattr("nih.agents.nodes.action_arbiter.rank_actions", _fake_rank_actions)
    model = _scripted_model(scripted_chat_model)
    monkeypatch.setattr(
        "nih.agents.nodes.action_arbiter.get_chat_model", lambda settings=None: model
    )

    def _raise_unknown(
        action_id: str, targets: object, as_of: object, backend: object = None
    ) -> object:
        raise KeyError(f"unknown action_id {action_id!r}")

    monkeypatch.setattr("nih.agents.nodes.action_arbiter.check_action", _raise_unknown)

    result = action_arbiter(_state(proposed_action_id="ACT-NOT-REAL"))

    assert result["proposed_action_review"] is None
    assert result["recommended_action_id"] in {"ACT-CSR-QOS-01", "ACT-CSR-RB-01"}


def test_action_arbiter_with_no_winning_hypothesis_assesses_nothing() -> None:
    state = InvestigationState(
        request=RequestContext(
            question="q", as_of=AS_OF, incident=IncidentRef(ring_id="A", severity="warning")
        ),
        hypotheses=[],
    )

    result = action_arbiter(state)

    assert result["action_assessments"] == []
    assert result.get("recommended_action_id") is None


def test_action_arbiter_with_no_incident_assesses_nothing() -> None:
    state = InvestigationState(request=RequestContext(question="q", as_of=AS_OF, incident=None))

    result = action_arbiter(state)

    assert result["action_assessments"] == []
    assert result["usage"] == []
