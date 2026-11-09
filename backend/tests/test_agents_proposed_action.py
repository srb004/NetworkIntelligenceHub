"""Tests for the "should we do X?" proposed-action flow (M5-B).

`action_arbiter`'s own handling of `proposed_action_id` (extraction ->
`check_action` -> `proposed_action_review`) is covered in
`test_agents_action_arbiter.py`; this file covers `report_writer`'s
projection of that review into the final report/markdown.
"""

from __future__ import annotations

from datetime import datetime

from nih.agents.nodes.report_writer import _no_fault_report, _render_proposed_action_section
from nih.agents.state import InvestigationState, RequestContext
from nih.tools.actions import ActionAssessment, PreconditionCheck

AS_OF = datetime(2026, 10, 30, 19, 15)


def _assessment(
    eligible: bool, failed_checks: list[PreconditionCheck] | None = None
) -> ActionAssessment:
    return ActionAssessment(
        action_id="ACT-STEER-01",
        action_name="Traffic steering",
        eligible=eligible,
        checks=failed_checks or [],
        failed_checks=failed_checks or [],
        risk_tier=2,
        approval_required="NOC tier 2 ack",
        blast_radius_limit="<= 6 cells",
        verification="v",
        rollback="r",
    )


def test_render_proposed_action_section_when_eligible() -> None:
    review = _assessment(eligible=True)

    lines = _render_proposed_action_section(review)

    assert any("**Yes**" in line for line in lines)
    assert any("ACT-STEER-01" in line for line in lines)


def test_render_proposed_action_section_when_not_eligible() -> None:
    failed = [
        PreconditionCheck(
            name="prb", rule_text="PRB < 70%", observed_value=90.0, threshold=70.0, passed=False
        )
    ]
    review = _assessment(eligible=False, failed_checks=failed)

    lines = _render_proposed_action_section(review)

    assert any("**No**" in line for line in lines)
    assert any("PRB < 70%" in line for line in lines)


def test_render_proposed_action_section_absent_when_no_question_asked() -> None:
    assert _render_proposed_action_section(None) == []


def test_no_fault_report_still_carries_the_proposed_action_review() -> None:
    state = InvestigationState(
        request=RequestContext(question="should we steer?", as_of=AS_OF, incident=None),
        proposed_action_review=_assessment(eligible=False),
    )

    report = _no_fault_report(state, [])

    assert report.proposed_action_review is not None
    assert report.proposed_action_review.action_id == "ACT-STEER-01"
    assert "Proposed Action Review" in report.markdown
