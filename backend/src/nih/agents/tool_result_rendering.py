"""Render a `nih.tools.*` result into compact transcript text for an LLM tool-calling loop.

Where this sits in the flow:
    nih.tools.evidence (ToolResult/Evidence) -> [this module] ->
    nih.agents.nodes._specialist_base.run_specialist and nih.agents.ask_agent
    (both feed this text back into a `ToolMessage` after each tool call).

What it does:
    `_tool_message_summary` turns a tool call's raw result object into the
    text a tool-calling loop reasons over next turn: each evidence item's
    title/summary plus a capped sample of its individual rows. Shared by
    every agent that runs a `bind_tools` loop so the row-sampling rules
    (count, truncation length) stay in exactly one place.

Key domain notes:
    - A count/summary alone (e.g. "16 changes") isn't enough for an agent to
      name the *specific* suspect record (a change's summary/build, a
      specific alarm's probable cause); row-level detail is what citation
      and real reasoning need, capped so an alarm-heavy result (dozens of
      rows) doesn't flood the transcript.
"""

from __future__ import annotations

# How many individual rows of an Evidence's data to show the model per tool
# result, and how long each rendered row line may be.
_MAX_ROWS_SHOWN_PER_EVIDENCE = 8
_MAX_ROW_TEXT_LENGTH = 220


def _render_row(row: dict[str, object]) -> str:
    """Render one evidence row as a compact `key=value, ...` line, truncated if long."""
    text = ", ".join(f"{k}={v}" for k, v in row.items())
    return text if len(text) <= _MAX_ROW_TEXT_LENGTH else f"{text[:_MAX_ROW_TEXT_LENGTH]}..."


def _tool_message_summary(result: object) -> str:
    """A compact text summary of a tool result, for the Phase-1 transcript.

    Callers reason over this text, not the raw `ToolResult` object. Includes
    each evidence item's `title`/`summary` (the aggregate numbers) AND a
    sample of its individual `rows` (the specific records needed to name a
    suspect change/alarm/build, not just a count of them).

    Args:
        result: Whatever a bound tool's handler returned this call -- usually
            a `nih.tools.evidence.ToolResult`, but some tools (e.g.
            `detect_anomalies`/`group_incidents`) return a plain list/tuple
            instead, which falls back to `str(result)`.

    Returns:
        Text to feed back into the transcript as a `ToolMessage`.
    """
    evidence = getattr(result, "evidence", None)
    warnings = getattr(result, "warnings", None)
    if evidence is not None:
        lines: list[str] = []
        for e in evidence:
            lines.append(f"- [{e.evidence_id}] {e.title}: {e.summary}")
            shown = e.rows[:_MAX_ROWS_SHOWN_PER_EVIDENCE]
            for row in shown:
                lines.append(f"    row: {_render_row(row)}")
            remaining = e.row_count - len(shown)
            if remaining > 0:
                lines.append(f"    ... ({remaining} more row(s) not shown)")
        if warnings:
            lines.extend(f"(warning: {w})" for w in warnings)
        return "\n".join(lines) if lines else "no evidence returned"
    return str(result)
