"""Shared pytest fixtures for the nih backend test suite.

Where this sits in the flow:
    Used by `test_tools_asof.py` and any other test that wants to prove an
    `AsOfFilter`'s `where_sql` actually filters a DataFrame the way the SQL
    text implies, without standing up a full tool/backend stack. Also used
    by `tests/test_agents_*.py` (M5-A), which need a scripted, no-network
    chat model to exercise `nih.agents` wiring deterministically.

What it does:
    `tmp_duckdb_frame` registers a DataFrame in a throwaway in-memory DuckDB
    connection and runs it through `asof.AsOfFilter.where_sql`/`params`,
    exercising the exact dialect translation (`nih.data.dialect`) every real
    tool query goes through.

    `ScriptedChatModel` is a minimal `BaseChatModel` double: `.invoke()`
    returns the next message from a scripted `responses` list (so a
    tool-calling loop can be scripted turn-by-turn), and
    `.with_structured_output(schema)` returns a tiny runnable whose
    `.invoke()` pops the next pre-built pydantic instance from
    `structured_responses` -- regardless of `schema`, since one investigation
    makes several different structured-output calls in a fixed sequence
    (supervisor's `DispatchDecision`, each specialist's `SpecialistFindings`,
    `HypothesisRankerOutput`, `ActionNarration`, `RCAReportDraft`).

Key domain notes:
    - LangChain's own `GenericFakeChatModel` raises `NotImplementedError`
      from `.bind_tools()` (confirmed directly against the installed
      langchain-core version) -- it cannot stand in for the tool-calling
      loop `nih.agents.nodes._specialist_base.run_specialist` uses, hence
      this small custom double instead.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import duckdb
import pandas as pd
import pytest
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import BaseModel, Field, PrivateAttr

from nih.data.dialect import to_duckdb_params
from nih.tools.asof import AsOfFilter


@pytest.fixture
def tmp_duckdb_frame() -> Callable[[pd.DataFrame, AsOfFilter], pd.DataFrame]:
    """Return a helper that filters `df` by `filt` through a real DuckDB round-trip."""

    def _run(df: pd.DataFrame, filt: AsOfFilter) -> pd.DataFrame:
        con = duckdb.connect(":memory:")
        try:
            con.register("frame", df)
            sql = to_duckdb_params(f"SELECT * FROM frame WHERE {filt.where_sql}")
            return con.execute(sql, filt.params).fetchdf()
        finally:
            con.close()

    return _run


class _StructuredCall:
    """The tiny runnable `ScriptedChatModel.with_structured_output` returns."""

    def __init__(self, model: ScriptedChatModel) -> None:
        self._model = model

    def invoke(self, _input: Any, config: Any = None, **_kwargs: Any) -> BaseModel:
        """Pop and return the next scripted structured response."""
        response = self._model.structured_responses[self._model._structured_index]
        self._model._structured_index += 1
        return response


class ScriptedChatModel(BaseChatModel):
    """A fully-scripted, no-network `BaseChatModel` double for agent-graph tests.

    `responses` scripts plain `.invoke()` calls (the Phase-1 tool-calling
    loop); `structured_responses` scripts every `.with_structured_output(...)`
    call, in the order the graph will make them.
    """

    responses: list[BaseMessage] = Field(default_factory=list)
    structured_responses: list[BaseModel] = Field(default_factory=list)
    _response_index: int = PrivateAttr(default=0)
    _structured_index: int = PrivateAttr(default=0)

    @property
    def _llm_type(self) -> str:
        return "scripted-chat-model"

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: Any = None,
        **kwargs: Any,
    ) -> ChatResult:
        """Return the next scripted response as a one-generation `ChatResult`."""
        message = self.responses[self._response_index]
        self._response_index += 1
        return ChatResult(generations=[ChatGeneration(message=message)])

    def bind_tools(self, tools: Any, **kwargs: Any) -> ScriptedChatModel:
        """Return `self` unchanged -- the script already encodes the desired tool_calls."""
        del tools, kwargs
        return self

    def with_structured_output(self, schema: Any, **kwargs: Any) -> _StructuredCall:
        """Return a runnable that pops the next scripted structured response."""
        del schema, kwargs
        return _StructuredCall(self)


@pytest.fixture
def scripted_chat_model() -> type[ScriptedChatModel]:
    """Expose `ScriptedChatModel` so tests can build one with their own script."""
    return ScriptedChatModel
