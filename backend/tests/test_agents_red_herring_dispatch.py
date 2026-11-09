"""Tests for the supervisor's deterministic weather/power pre-dispatch check (M5-B)."""

from __future__ import annotations

from datetime import datetime

import pytest

from nih.agents.nodes.supervisor import _active_external_factors, _correct_dispatch
from nih.agents.state import DispatchDecision, IncidentRef
from nih.tools.evidence import Evidence, ToolResult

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


def test_active_weather_alert_forces_power_weather_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "nih.agents.nodes.supervisor.get_weather_alerts",
        lambda as_of: ToolResult(evidence=[_evidence("weather:1")]),
    )
    monkeypatch.setattr(
        "nih.agents.nodes.supervisor.get_power_status",
        lambda site_id, as_of: ToolResult(evidence=[_evidence("power:backup")]),
    )
    incident = IncidentRef(ring_id="A", site_ids=["SITE1"])

    assert _active_external_factors(incident, AS_OF) is True


def test_active_power_alarm_forces_power_weather_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "nih.agents.nodes.supervisor.get_weather_alerts", lambda as_of: ToolResult(evidence=[])
    )
    monkeypatch.setattr(
        "nih.agents.nodes.supervisor.get_power_status",
        lambda site_id, as_of: ToolResult(
            evidence=[_evidence("power:backup"), _evidence("power:alarms")]
        ),
    )
    incident = IncidentRef(ring_id="A", site_ids=["SITE1"])

    assert _active_external_factors(incident, AS_OF) is True


def test_no_active_factors_does_not_force_the_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "nih.agents.nodes.supervisor.get_weather_alerts", lambda as_of: ToolResult(evidence=[])
    )
    monkeypatch.setattr(
        "nih.agents.nodes.supervisor.get_power_status",
        lambda site_id, as_of: ToolResult(evidence=[_evidence("power:backup")]),
    )
    incident = IncidentRef(ring_id="A", site_ids=["SITE1"])

    assert _active_external_factors(incident, AS_OF) is False


def test_correct_dispatch_adds_power_weather_agent_when_factors_active() -> None:
    decision = DispatchDecision(agents_to_dispatch=["ran_agent"], reasoning="r")
    incident = IncidentRef(ring_id="A", site_ids=["SITE1"], top_symptoms=[])

    result = _correct_dispatch(decision, {}, incident, external_factors_active=True)

    assert "power_weather_agent" in result


def test_correct_dispatch_omits_power_weather_agent_when_factors_absent() -> None:
    decision = DispatchDecision(agents_to_dispatch=["ran_agent"], reasoning="r")
    incident = IncidentRef(ring_id="A", site_ids=["SITE1"], top_symptoms=[])

    result = _correct_dispatch(decision, {}, incident, external_factors_active=False)

    assert "power_weather_agent" not in result
