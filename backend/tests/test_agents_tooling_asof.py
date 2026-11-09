"""Tests proving `as_of` cannot be seen or overridden by the LLM (principle #2).

Where this sits in the flow:
    Exercises `nih.agents.tooling._strip_as_of`/`_make_handler` directly
    against a synthetic `ToolSpec`, isolating the enforcement mechanism from
    any real `nih.tools.*` function or data backend.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import pytest
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, ValidationError

from nih.agents.state import TraceEvent
from nih.agents.tooling import ToolCallBudget, _make_handler, _strip_as_of
from nih.tools.registry import ToolSpec

BOUND_AS_OF = datetime(2026, 10, 30, 19, 15)
LLM_SUPPLIED_AS_OF = "2099-01-01T00:00:00"


class _FakeArgs(BaseModel):
    """A stand-in for a real `nih.tools.*` args model: always has `as_of`."""

    site_id: str
    as_of: datetime


@dataclass
class _FakeResult:
    evidence: list[object]


def _build_tool(calls: list[dict[str, object]]) -> StructuredTool:
    """Wire a synthetic tool through the real `_strip_as_of`/`_make_handler` path."""

    def fake_handler(site_id: str, as_of: datetime, backend: object | None = None) -> _FakeResult:
        calls.append({"site_id": site_id, "as_of": as_of})
        return _FakeResult(evidence=[])

    spec = ToolSpec(
        name="fake_tool", description="a fake tool", args_model=_FakeArgs, handler=fake_handler
    )
    stripped_args_model = _strip_as_of(spec.args_model)
    handler = _make_handler(
        spec, BOUND_AS_OF, "ran_agent", ToolCallBudget(limit=10), emit=lambda _e: None, cache={}
    )
    return StructuredTool.from_function(
        func=handler, name=spec.name, description=spec.description, args_schema=stripped_args_model
    )


def test_stripped_schema_has_no_as_of_field() -> None:
    stripped = _strip_as_of(_FakeArgs)

    assert "as_of" not in stripped.model_fields
    assert "site_id" in stripped.model_fields


def test_llm_supplied_as_of_is_rejected() -> None:
    calls: list[dict[str, object]] = []
    tool = _build_tool(calls)

    with pytest.raises(ValidationError):
        tool.invoke({"site_id": "MKC021", "as_of": LLM_SUPPLIED_AS_OF})

    # The handler never even ran -- validation failed before the closure was reached.
    assert calls == []


def test_valid_call_reaches_handler_with_the_bound_as_of() -> None:
    calls: list[dict[str, object]] = []
    tool = _build_tool(calls)

    tool.invoke({"site_id": "MKC021"})

    assert calls == [{"site_id": "MKC021", "as_of": BOUND_AS_OF}]


def test_handler_emits_tool_call_and_tool_result_trace_events() -> None:
    events: list[TraceEvent] = []
    spec = ToolSpec(
        name="fake_tool",
        description="d",
        args_model=_FakeArgs,
        handler=lambda site_id, as_of, backend=None: _FakeResult(evidence=[]),
    )
    handler = _make_handler(
        spec, BOUND_AS_OF, "ran_agent", ToolCallBudget(limit=10), events.append, cache={}
    )

    handler(site_id="MKC021")

    assert [e.kind for e in events] == ["tool_call", "tool_result"]
