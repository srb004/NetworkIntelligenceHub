"""`POST /api/ask/stream` -- "Ask the Network": a live, tool-calling SSE agent.

Where this sits in the flow:
    nih.agents.ask_agent (the two-phase tool-calling agent) -> [this module]
    -> the portal's Ask the Network page, via Server-Sent Events.

What it does:
    `POST /api/ask/stream` runs one agent turn, forwarding every `TraceEvent`
    the agent emits live (tool calls/results as they happen), then a final
    `answer` event with the structured `AskAgentAnswer`.

Key domain notes:
    - Mirrors `nih.api.routers.rca`'s SSE architecture exactly: the blocking
      agent call runs on a worker thread, relayed to the async SSE generator
      through a thread-safe `queue.Queue` polled via `asyncio.to_thread`, so
      the event loop is never blocked. Uses the same `SSE_LINE_SEPARATOR`
      (`nih.api.sse`) for the same reason (a CRLF pair must never be split
      across network chunks).
    - The entire agent call sits inside the background thread's
      `try/except Exception`, so any failure (LLM unreachable, an
      unrecoverable tool error, structured-output parsing failure) becomes
      one `event: error` message over the already-open stream, never an
      unhandled mid-stream 500.
"""

from __future__ import annotations

import asyncio
import json
import logging
import queue
import threading
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field
from sse_starlette.sse import EventSourceResponse

from nih.agents.ask_agent import AskAgentAnswer, AskChatTurn, run_ask_agent
from nih.agents.state import TraceEvent
from nih.api.sse import SSE_LINE_SEPARATOR

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/ask", tags=["ask"])

# The frontend may resend more; this is a defensive cap independent of it
# (nih.agents.ask_agent.run_ask_agent applies the same cap again internally).
_MAX_HISTORY_TURNS = 6


class AskStreamRequest(BaseModel):
    """Request body for `POST /api/ask/stream`."""

    question: str
    as_of: datetime
    history: list[AskChatTurn] = Field(default_factory=list)


_QueueItem = tuple[Literal["trace", "done", "error"], Any]


def _run_ask_agent_in_background(
    payload: AskStreamRequest, events: queue.Queue[_QueueItem]
) -> None:
    """Run `run_ask_agent` to completion, pushing every event onto `events`.

    Runs on a worker thread (started by the route handler) so the blocking
    agent call never blocks the asyncio event loop.
    """
    try:

        def _emit(event: TraceEvent) -> None:
            events.put(("trace", event))

        answer = run_ask_agent(
            payload.question, payload.as_of, payload.history[-_MAX_HISTORY_TURNS:], _emit
        )
        events.put(("done", answer))
    except Exception as exc:  # noqa: BLE001 - surfaced to the client, not swallowed
        logger.exception("ask stream: agent failed")
        events.put(("error", str(exc)))


@router.post("/stream")
async def stream_ask(payload: AskStreamRequest) -> EventSourceResponse:
    """Answer one free-text question, streaming the agent's tool-call trace live over SSE.

    Args:
        payload: The question, replay clock, and prior-turn history.

    Returns:
        An SSE stream of `event: trace` messages (one per `TraceEvent`),
        ending in one `event: answer` message with the final `AskAgentAnswer`
        (or `event: error` if the agent turn failed).
    """
    events: queue.Queue[_QueueItem] = queue.Queue()
    thread = threading.Thread(
        target=_run_ask_agent_in_background, args=(payload, events), daemon=True
    )
    thread.start()

    async def event_generator() -> Any:
        while True:
            kind, data = await asyncio.to_thread(events.get)
            if kind == "trace":
                yield {"event": "trace", "data": data.model_dump_json()}
            elif kind == "error":
                yield {"event": "error", "data": json.dumps({"message": data})}
                return
            else:  # done
                answer: AskAgentAnswer = data
                yield {"event": "answer", "data": answer.model_dump_json()}
                return

    return EventSourceResponse(event_generator(), sep=SSE_LINE_SEPARATOR)
