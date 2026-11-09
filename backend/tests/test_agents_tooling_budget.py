"""Tests for nih.agents.tooling.ToolCallBudget / MAX_TOOL_CALLS_PER_AGENT enforcement."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import pytest
from pydantic import BaseModel

from nih.agents.tooling import ToolBudgetExceededError, ToolCallBudget, _make_handler
from nih.tools.registry import ToolSpec

AS_OF = datetime(2026, 10, 30, 19, 15)


class _Args(BaseModel):
    x: int
    as_of: datetime


@dataclass
class _Result:
    evidence: list[object]


def test_budget_raises_once_limit_is_reached() -> None:
    budget = ToolCallBudget(limit=2)

    budget.check_and_increment("t")
    budget.check_and_increment("t")
    with pytest.raises(ToolBudgetExceededError):
        budget.check_and_increment("t")


def test_budget_enforced_through_the_real_handler_closure() -> None:
    calls: list[int] = []

    def fake_handler(x: int, as_of: datetime, backend: object | None = None) -> _Result:
        calls.append(x)
        return _Result(evidence=[])

    spec = ToolSpec(name="fake_tool", description="d", args_model=_Args, handler=fake_handler)
    budget = ToolCallBudget(limit=2)
    invoke = _make_handler(spec, AS_OF, "ran_agent", budget, emit=lambda _e: None, cache={})

    invoke(x=1)
    invoke(x=2)
    with pytest.raises(ToolBudgetExceededError):
        invoke(x=3)

    assert calls == [1, 2]
    assert budget.calls_made == 2
