""" "Ask the Network": one structured-output LLM call picks a query template, never raw SQL.

Where this sits in the flow:
    nih.tools.query_library (Q01-Q20 templates) -> [this module] ->
    nih.api.routers.ask (`POST /api/ask`) -> the portal's Ask the Network page (M9).

What it does:
    `answer_question` shows the LLM every approved template's id/question/
    description/params (never SQL), asks it to pick one template id plus
    typed params via structured output, then runs that exact template through
    `run_query_template` -- the only SQL the natural-language feature may ever
    execute (CLAUDE.md data rule: "Text-to-SQL is limited to the approved
    templates").

Key domain notes:
    - The LLM's choice is still fully validated downstream: `run_query_template`
      rejects an unknown id or an ill-typed/unknown param before any SQL runs
      (`QueryTemplate`'s pydantic args model, `extra="forbid"`). A bad pick
      degrades to a warning-only answer, never an exception surfaced to the UI.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, cast

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel, Field

from nih.llm.factory import get_chat_model
from nih.tools.evidence import ToolResult
from nih.tools.query_library import list_query_templates, run_query_template

logger = logging.getLogger(__name__)

_SYSTEM_PROMPT = """You are the query router for the Network Intelligence Hub's \
"Ask the Network" feature. Pick exactly one approved query template id that best \
answers the user's question, and typed parameter values for it. Never invent a \
template id or a parameter name that isn't listed. If no template fits, pick the \
closest one and explain the mismatch in `reasoning`."""


class AskDecision(BaseModel):
    """The router LLM's structured-output template choice."""

    query_id: str = Field(description="One of the approved template ids, e.g. 'Q01'.")
    params: dict[str, Any] = Field(
        default_factory=dict, description="Parameter name -> value for the chosen template."
    )
    reasoning: str = Field(description="One sentence on why this template answers the question.")


class AskAnswer(BaseModel):
    """The final answer shown on the Ask the Network page."""

    question: str
    query_id: str | None
    template_question: str | None
    summary: str
    columns: list[str] = Field(default_factory=list)
    rows: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def _build_prompt(question: str) -> list[SystemMessage | HumanMessage]:
    """Build the router prompt: every template's id/question/description/params, never SQL."""
    catalog = list_query_templates()
    lines = [
        f"- {t['id']}: {t['question']} ({t['description']}) "
        f"params={[p['name'] + ':' + p['type'] for p in t['params']]}"
        for t in catalog
    ]
    catalog_text = "\n".join(lines)
    return [
        SystemMessage(content=_SYSTEM_PROMPT),
        HumanMessage(content=f"Approved templates:\n{catalog_text}\n\nUser question: {question!r}"),
    ]


def answer_question(
    question: str,
    as_of: datetime,
    chat_model: BaseChatModel | None = None,
    backend: Any | None = None,
) -> AskAnswer:
    """Answer a free-text network question via exactly one approved query template.

    Args:
        question: The user's free-text question.
        as_of: Replay clock; no data after this instant is read.
        chat_model: Chat model to route with. Defaults to `get_chat_model()`.
        backend: Data backend to run the chosen template against. Defaults to
            `run_query_template`'s own default (`get_backend()`).

    Returns:
        An `AskAnswer` with the chosen template's table + summary, or a
        warning-only answer if the LLM's choice didn't validate.
    """
    chat_model = chat_model or get_chat_model()
    # `with_structured_output` is typed to allow `include_raw`'s `dict` return shape;
    # this call never passes that kwarg, so the result is always an `AskDecision`.
    decision = cast(
        AskDecision, chat_model.with_structured_output(AskDecision).invoke(_build_prompt(question))
    )
    logger.info("ask: router decision", extra={"query_id": decision.query_id, "question": question})

    try:
        result: ToolResult = run_query_template(decision.query_id, decision.params, as_of, backend)
    except (ValueError, KeyError) as exc:
        logger.warning(
            "ask: chosen template failed validation",
            extra={"query_id": decision.query_id, "error": str(exc)},
        )
        return AskAnswer(
            question=question,
            query_id=decision.query_id,
            template_question=None,
            summary=f"Could not answer: {exc}",
            warnings=[str(exc)],
        )

    if not result.evidence:
        return AskAnswer(
            question=question,
            query_id=decision.query_id,
            template_question=None,
            summary="No matching data found.",
            warnings=result.warnings,
        )

    evidence = result.evidence[0]
    templates_by_id = {t["id"]: t for t in list_query_templates()}
    return AskAnswer(
        question=question,
        query_id=decision.query_id,
        template_question=templates_by_id.get(decision.query_id, {}).get("question"),
        summary=evidence.summary,
        columns=evidence.columns,
        rows=evidence.rows,
        warnings=result.warnings,
    )
