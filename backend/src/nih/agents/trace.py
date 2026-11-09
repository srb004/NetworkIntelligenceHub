"""Best-effort live trace emission via LangGraph's custom stream mode.

Where this sits in the flow:
    Every node/tool call site in nih.agents.{tooling,nodes.*} -> [this
    module] -> `graph.stream(..., stream_mode="custom")` -> nih.api (M6,
    forwards to the UI over SSE unchanged).

What it does:
    `append_trace` is the one place every node appends a `TraceEvent` to its
    local trace list -- it both keeps that list (the authoritative record,
    merged into `InvestigationState.trace` via its reducer) AND mirrors the
    same event to LangGraph's active stream writer, if one is active.

Key domain notes:
    - `get_stream_writer()` raises outside an active `graph.invoke()`/
      `.stream()` run -- `RuntimeError` with no runnable context at all
      (e.g. a node function called directly in a unit test), or `KeyError`
      when called from inside some other Runnable's context that lacks
      LangGraph's own runtime config key (e.g. a `StructuredTool.invoke()`
      call made outside a compiled graph, as every `nih.agents.tooling` unit
      test does). Both are deliberately swallowed so every node/tool stays
      directly callable in a test without needing a full compiled graph.
"""

from __future__ import annotations

from langgraph.config import get_stream_writer

from nih.agents.state import TraceEvent


def append_trace(trace: list[TraceEvent], event: TraceEvent) -> None:
    """Append `event` to `trace` and mirror it to the live stream writer, if any.

    Args:
        trace: The node's local trace-event list (mutated in place).
        event: The event to record.
    """
    trace.append(event)
    try:
        writer = get_stream_writer()
    except (RuntimeError, KeyError):
        return
    writer(event.model_dump(mode="json"))
