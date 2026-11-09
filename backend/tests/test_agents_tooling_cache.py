"""Tests for nih.agents.tooling's per-turn tool-call cache (M5-B, speed)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import pytest
from pydantic import BaseModel

from nih.agents.state import TraceEvent
from nih.agents.tooling import ToolCallBudget, _make_handler
from nih.tools.registry import ToolSpec

AS_OF = datetime(2026, 10, 30, 19, 15)


class _Args(BaseModel):
    x: int
    as_of: datetime


@dataclass
class _Result:
    evidence: list[object]


def test_repeated_identical_call_hits_the_handler_once() -> None:
    calls: list[int] = []

    def fake_handler(x: int, as_of: datetime, backend: object | None = None) -> _Result:
        calls.append(x)
        return _Result(evidence=[])

    spec = ToolSpec(name="fake_tool", description="d", args_model=_Args, handler=fake_handler)
    budget = ToolCallBudget(limit=10)
    cache: dict[tuple[str, str], object] = {}
    invoke = _make_handler(spec, AS_OF, "ran_agent", budget, emit=lambda _e: None, cache=cache)

    first = invoke(x=1)
    second = invoke(x=1)

    assert calls == [1]
    assert first is second
    assert budget.calls_made == 1


def test_cache_hit_does_not_consume_budget_and_emits_a_decision_event() -> None:
    events: list[TraceEvent] = []
    spec = ToolSpec(
        name="fake_tool",
        description="d",
        args_model=_Args,
        handler=lambda x, as_of, backend=None: _Result(evidence=[]),
    )
    budget = ToolCallBudget(limit=1)
    cache: dict[tuple[str, str], object] = {}
    invoke = _make_handler(spec, AS_OF, "ran_agent", budget, events.append, cache)

    invoke(x=1)
    invoke(x=1)  # a second identical call must not raise ToolBudgetExceededError

    assert budget.calls_made == 1
    assert [e.kind for e in events] == ["tool_call", "tool_result", "decision"]


def test_different_arguments_are_not_cached_together() -> None:
    calls: list[int] = []

    def fake_handler(x: int, as_of: datetime, backend: object | None = None) -> _Result:
        calls.append(x)
        return _Result(evidence=[])

    spec = ToolSpec(name="fake_tool", description="d", args_model=_Args, handler=fake_handler)
    budget = ToolCallBudget(limit=10)
    cache: dict[tuple[str, str], object] = {}
    invoke = _make_handler(spec, AS_OF, "ran_agent", budget, emit=lambda _e: None, cache=cache)

    invoke(x=1)
    invoke(x=2)

    assert calls == [1, 2]
    assert budget.calls_made == 2


@pytest.mark.parametrize("agent_name", ["ran_agent"])
def test_cache_is_scoped_per_bind_tools_for_call(agent_name: str) -> None:
    """Two separate `bind_tools_for` invocations never share a cache."""
    from nih.agents.tooling import bind_tools_for

    tools_a, _budget_a = bind_tools_for(agent_name, AS_OF, emit=lambda _e: None)
    tools_b, _budget_b = bind_tools_for(agent_name, AS_OF, emit=lambda _e: None)

    assert tools_a is not tools_b
    assert {t.name for t in tools_a} == {t.name for t in tools_b}
