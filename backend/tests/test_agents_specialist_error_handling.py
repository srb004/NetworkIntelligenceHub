"""Tests proving a specialist's LLM/tool failure degrades, never crashes the graph."""

from __future__ import annotations

from datetime import datetime
from typing import cast

import pytest

from nih.agents.nodes.transport_agent import transport_agent
from nih.agents.state import AgentError, InvestigationState, RequestContext, TraceEvent

AS_OF = datetime(2026, 10, 30, 19, 15)


class _BoomModel:
    """A fake chat model whose `.bind_tools()` always raises."""

    def bind_tools(self, _tools: object) -> _BoomModel:
        raise RuntimeError("boom: the model backend is unreachable")


def test_specialist_llm_failure_degrades_to_agent_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "nih.agents.nodes._specialist_base.get_chat_model", lambda settings=None: _BoomModel()
    )
    state = InvestigationState(request=RequestContext(question="why is R3 degrading?", as_of=AS_OF))

    result = transport_agent(state)

    errors = cast(list[AgentError], result["errors"])
    trace = cast(list[TraceEvent], result["trace"])

    assert result["findings"] == []
    assert len(errors) == 1
    assert errors[0].node == "transport_agent"
    assert "boom" in errors[0].message
    assert any(e.kind == "error" for e in trace)
    # No evidence/other keys are expected on the degraded path.
    assert "evidence" not in result
