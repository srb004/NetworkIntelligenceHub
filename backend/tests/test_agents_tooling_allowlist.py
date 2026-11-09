"""Tests for nih.agents.tooling.AGENT_TOOL_ALLOWLIST / bind_tools_for.

No network/LLM calls -- only checks tool-name resolution and that
`bind_tools_for` returns exactly (and only) the allow-listed tools.
"""

from __future__ import annotations

from datetime import datetime

import pytest

from nih.agents.state import SPECIALIST_AGENT_NAMES
from nih.agents.tooling import AGENT_TOOL_ALLOWLIST, bind_tools_for
from nih.tools.registry import get_tool

AS_OF = datetime(2026, 10, 30, 19, 15)


def test_every_specialist_has_an_allowlist_entry() -> None:
    assert set(AGENT_TOOL_ALLOWLIST) == set(SPECIALIST_AGENT_NAMES)


def test_every_allowlisted_tool_name_is_registered() -> None:
    for tool_names in AGENT_TOOL_ALLOWLIST.values():
        for tool_name in tool_names:
            get_tool(tool_name)  # raises KeyError if the name is unknown/a typo


@pytest.mark.parametrize("agent_name", sorted(AGENT_TOOL_ALLOWLIST))
def test_bind_tools_for_returns_exactly_the_allowlisted_tools(agent_name: str) -> None:
    tools, _budget = bind_tools_for(agent_name, AS_OF, emit=lambda _e: None)

    assert {t.name for t in tools} == set(AGENT_TOOL_ALLOWLIST[agent_name])


def test_transport_agent_never_gets_a_power_or_weather_tool() -> None:
    tools, _budget = bind_tools_for("transport_agent", AS_OF, emit=lambda _e: None)

    assert "get_power_status" not in {t.name for t in tools}
    assert "get_weather_alerts" not in {t.name for t in tools}


def test_action_tools_are_never_bound_to_any_specialist() -> None:
    # check_action/rank_actions are called deterministically in Python by
    # action_arbiter -- no specialist should ever get them as an LLM tool.
    for agent_name in AGENT_TOOL_ALLOWLIST:
        tools, _budget = bind_tools_for(agent_name, AS_OF, emit=lambda _e: None)
        names = {t.name for t in tools}
        assert "check_action" not in names
        assert "rank_actions" not in names
        assert "detect_anomalies" not in names
        assert "group_incidents" not in names
