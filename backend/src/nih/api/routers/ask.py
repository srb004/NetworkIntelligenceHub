"""`POST /api/ask` -- "Ask the Network" in natural language, via an approved query template.

Where this sits in the flow:
    nih.tools.ask (LLM template router + run_query_template) -> [this
    module] -> the portal's Ask the Network page (M9).
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from langchain_core.language_models.chat_models import BaseChatModel
from pydantic import BaseModel

from nih.api.deps import get_default_chat_model
from nih.tools.ask import AskAnswer, answer_question

router = APIRouter(prefix="/api/ask", tags=["ask"])


class AskRequest(BaseModel):
    """Request body for `POST /api/ask`."""

    question: str
    as_of: datetime


@router.post("", response_model=AskAnswer)
def post_ask(
    payload: AskRequest, chat_model: BaseChatModel = Depends(get_default_chat_model)
) -> AskAnswer:
    """Answer a free-text network question via exactly one approved query template.

    Args:
        payload: The question and replay clock.
        chat_model: Chat model (test-overridable via FastAPI `Depends`).

    Returns:
        An `nih.tools.ask.AskAnswer` with the chosen template's table + summary.
    """
    return answer_question(payload.question, payload.as_of, chat_model=chat_model)
