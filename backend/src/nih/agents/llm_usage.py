"""Token-usage instrumentation: every LLM call site routes through here (M5-B).

Where this sits in the flow:
    Every `nih.agents.nodes.*` LLM call site -> [this module] ->
    `InvestigationState.usage` (merged via its `operator.add` reducer) ->
    `tests/eval/run_eval.py` (cost/latency reporting).

What it does:
    `invoke_tracked`/`invoke_structured_tracked` wrap a plain `.invoke()` and a
    `.with_structured_output(...).invoke()` call respectively, extracting
    `usage_metadata` from the underlying `AIMessage` and appending one
    `UsageRecord` to a caller-supplied list -- the one place every node's
    token/cost visibility is implemented, so no node reimplements it.

Key domain notes:
    - `with_structured_output(schema, include_raw=True)` is what makes the
      raw `AIMessage` (and its `usage_metadata`) available at all -- without
      `include_raw`, only the parsed pydantic object is returned, with no way
      to recover token counts (verified against the installed langchain-openai
      source during M5-B planning).
    - A missing/`None` `usage_metadata` (e.g. a scripted test double with no
      real API call) degrades to an all-zero `UsageRecord` rather than
      raising -- usage tracking must never be able to break a real
      investigation.
"""

from __future__ import annotations

from typing import Any, TypeVar

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.runnables import Runnable
from pydantic import BaseModel

from nih.agents.state import UsageRecord

T = TypeVar("T", bound=BaseModel)


def _model_label(model: object) -> str:
    """Best-effort human-readable model/deployment name for a `UsageRecord`.

    `ChatOpenAI.model_name` holds the plain-OpenAI model name; `AzureChatOpenAI`
    leaves `model_name` `None` and holds the deployment name in
    `deployment_name` instead (confirmed against the installed langchain-openai
    version) -- falls back to the Python class name if neither is set.
    """
    return (
        getattr(model, "model_name", None)
        or getattr(model, "deployment_name", None)
        or type(model).__name__
    )


def _record_from_message(node: str, model_name: str, message: AIMessage) -> UsageRecord:
    """Build a `UsageRecord` from an `AIMessage`'s `usage_metadata`, if present."""
    usage = message.usage_metadata
    if usage is None:
        return UsageRecord(
            node=node, model=model_name, input_tokens=0, output_tokens=0, total_tokens=0
        )
    return UsageRecord(
        node=node,
        model=model_name,
        input_tokens=usage.get("input_tokens", 0),
        output_tokens=usage.get("output_tokens", 0),
        total_tokens=usage.get("total_tokens", 0),
    )


def invoke_tracked(
    model: Runnable[Any, AIMessage],
    messages: list[BaseMessage],
    node: str,
    usage: list[UsageRecord],
) -> AIMessage:
    """Call `model.invoke(messages)`, appending one `UsageRecord` to `usage`.

    Args:
        model: A chat model, plain or `.bind_tools(...)`-wrapped (both
            support `.invoke()`; a bound wrapper just degrades `_model_label`
            to the wrapper's class name, cosmetic only).
        messages: The conversation to send.
        node: This call's node name, for the usage record.
        usage: The node's local usage-record list (mutated in place).

    Returns:
        The model's `AIMessage` response, unchanged.
    """
    response = model.invoke(messages)
    assert isinstance(response, AIMessage)
    usage.append(_record_from_message(node, _model_label(model), response))
    return response


def invoke_structured_tracked(
    model: BaseChatModel,
    schema: type[T],
    messages: list[BaseMessage] | str,
    node: str,
    usage: list[UsageRecord],
) -> T:
    """Call `model.with_structured_output(schema, include_raw=True)`, tracking usage.

    Args:
        model: A plain (not already `with_structured_output`-wrapped) chat model.
        schema: The pydantic schema to parse the response into.
        messages: The conversation (or a single prompt string) to send.
        node: This call's node name, for the usage record.
        usage: The node's local usage-record list (mutated in place).

    Returns:
        The parsed `schema` instance.

    Raises:
        ValueError: If the model's output failed to parse into `schema`.
    """
    structured = model.with_structured_output(schema, include_raw=True)
    result = structured.invoke(messages)
    assert isinstance(result, dict)
    raw = result["raw"]
    assert isinstance(raw, AIMessage)
    usage.append(_record_from_message(node, _model_label(model), raw))

    if result["parsing_error"] is not None:
        raise ValueError(f"{node}: structured-output parsing failed: {result['parsing_error']}")
    parsed = result["parsed"]
    assert isinstance(parsed, schema)
    return parsed
