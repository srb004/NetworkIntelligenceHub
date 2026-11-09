"""Tests for nih.agents.llm_usage: token-usage tracking on every LLM call (M5-B)."""

from __future__ import annotations

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import BaseModel

from nih.agents.llm_usage import invoke_structured_tracked, invoke_tracked
from nih.agents.state import UsageRecord


class _Schema(BaseModel):
    answer: str


def test_invoke_tracked_extracts_usage_from_the_response(scripted_chat_model: type) -> None:
    message = AIMessage(
        content="hi",
        usage_metadata={"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
    )
    model = scripted_chat_model(responses=[message])
    usage: list[UsageRecord] = []

    result = invoke_tracked(model, [SystemMessage("s"), HumanMessage("h")], "ran_agent", usage)

    assert result is message
    assert len(usage) == 1
    assert usage[0].node == "ran_agent"
    assert usage[0].input_tokens == 10
    assert usage[0].output_tokens == 5
    assert usage[0].total_tokens == 15


def test_invoke_tracked_degrades_to_zero_usage_when_metadata_missing(
    scripted_chat_model: type,
) -> None:
    model = scripted_chat_model(responses=[AIMessage(content="hi")])
    usage: list[UsageRecord] = []

    invoke_tracked(model, [HumanMessage("h")], "ran_agent", usage)

    assert usage[0].input_tokens == 0
    assert usage[0].output_tokens == 0
    assert usage[0].total_tokens == 0


def test_invoke_structured_tracked_extracts_usage_and_returns_parsed(
    scripted_chat_model: type,
) -> None:
    model = scripted_chat_model(
        structured_responses=[_Schema(answer="yes")],
        structured_usage=[{"input_tokens": 20, "output_tokens": 8, "total_tokens": 28}],
    )
    usage: list[UsageRecord] = []

    result = invoke_structured_tracked(
        model, _Schema, [HumanMessage("h")], "hypothesis_ranker", usage
    )

    assert result == _Schema(answer="yes")
    assert len(usage) == 1
    assert usage[0].node == "hypothesis_ranker"
    assert usage[0].total_tokens == 28


def test_invoke_structured_tracked_with_no_scripted_usage_degrades_to_zero(
    scripted_chat_model: type,
) -> None:
    model = scripted_chat_model(structured_responses=[_Schema(answer="yes")])
    usage: list[UsageRecord] = []

    invoke_structured_tracked(model, _Schema, "a plain prompt string", "report_writer", usage)

    assert usage[0].total_tokens == 0
