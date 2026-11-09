"""Root Cause AI: live SSE trace streaming, cached-run replay, and save-as-named-run.

Where this sits in the flow:
    nih.agents.graph (the compiled RCA `StateGraph`) -> [this module] -> the
    portal's Root Cause AI page (M7), via Server-Sent Events.

What it does:
    `POST /api/rca/stream` runs one real investigation, forwarding every
    `TraceEvent` the graph emits live, then a final `report` event.
    `GET /api/rca/cached` lists every saved run's name (feeds the portal's
    "play a saved run" dropdown). `GET /api/rca/cached/{name}` replays a
    previously saved run's trace with realistic inter-event timing -- no LLM
    call, safe for a live demo. `POST /api/rca/save` writes the last
    completed `/stream` run to `data/runs/<name>.json` under a short,
    memorable name (e.g. "hero").

Key domain notes:
    - `stream_investigation`/`run_investigation` (nih.agents.graph) only
      offer "stream the trace" or "run to completion", not both at once --
      this module runs `build_graph().stream(..., stream_mode=["custom",
      "values"])` directly (the same call `scripts/run_rca.py` makes) so one
      investigation produces both the live trace and the final report,
      rather than invoking the graph twice.
    - The blocking `graph.stream()` call runs in a worker thread; its events
      are relayed to the async SSE generator through a plain thread-safe
      `queue.Queue`, polled via `asyncio.to_thread` so the event loop is
      never blocked waiting on the next item.
    - `_last_completed_run` is deliberately process-wide, in-memory, single-
      slot state (mirrors `scripts/run_rca.py`'s own "no persistence beyond
      one run" simplicity) -- there is no multi-user/concurrent-demo
      requirement for M6/M7.
"""

from __future__ import annotations

import asyncio
import json
import logging
import queue
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

# sse-starlette defaults to "\r\n" line separators; our browser parser
# (frontend/src/lib/sse.ts) splits events on "\n\n". Use plain "\n" so a
# CRLF pair can never be split across network chunks (bug seen 9 Nov).
SSE_LINE_SEPARATOR = "\n"

from nih.agents.graph import build_graph
from nih.agents.state import IncidentRef, InvestigationState, RequestContext
from nih.config.constants import CACHED_REPLAY_MAX_GAP_SECONDS, CACHED_REPLAY_MIN_GAP_SECONDS
from nih.data.factory import get_backend
from nih.tools.detect import detect_anomalies, group_incidents

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/rca", tags=["rca"])

_RUNS_DIR = Path("data/runs")

# Single-slot, process-wide "last completed /stream run" -- see module
# docstring. Saved to a named file by POST /api/rca/save.
_last_completed_run: InvestigationState | None = None


class RCAStreamRequest(BaseModel):
    """Request body for `POST /api/rca/stream`."""

    question: str
    as_of: datetime
    incident_id: str | None = None


class RCASaveRequest(BaseModel):
    """Request body for `POST /api/rca/save`."""

    name: str


class RCASaveResponse(BaseModel):
    """Response body for `POST /api/rca/save`."""

    name: str
    path: str


class RCACachedRunsResponse(BaseModel):
    """Response body for `GET /api/rca/cached`: every saved run's name."""

    names: list[str]


def _resolve_incident(incident_id: str | None, as_of: datetime) -> IncidentRef | None:
    """Look up a candidate incident by id among those detectable at `as_of`.

    Args:
        incident_id: An id from `GET /api/incidents`, or `None` to let the
            supervisor detect its own incident.
        as_of: Replay clock; no data after this instant is read.

    Returns:
        The matching `IncidentRef`, or `None` if `incident_id` is `None` or
        no longer matches a currently-detected candidate incident.
    """
    if incident_id is None:
        return None
    backend = get_backend()
    anomalies = detect_anomalies(as_of, backend=backend)
    incidents, _informational = group_incidents(anomalies, as_of, backend=backend)
    for incident in incidents:
        if incident.incident_id == incident_id:
            return IncidentRef(
                incident_id=incident.incident_id,
                ring_id=incident.ring_id,
                site_ids=incident.site_ids,
                scope=incident.scope,
                top_symptoms=incident.top_symptoms,
                severity=incident.severity,
            )
    logger.warning(
        "rca stream: incident_id not found among current candidates",
        extra={"incident_id": incident_id},
    )
    return None


_QueueItem = tuple[Literal["trace", "done", "error"], Any]


def _report_payload(state: InvestigationState) -> dict[str, Any]:
    """Build the `event: report` SSE payload: the report plus its full evidence store.

    `RCAReport.evidence_table` only carries a thin per-row projection
    (title/summary/verdict/tool_name) -- the UI's evidence cards need the
    full `Evidence` (rows/columns/source_tables/time_window) to render a
    mini table and a source/time-window footer, so the full `state.evidence`
    dict rides along here rather than widening `RCAReport` itself (that
    model is nih.agents' public contract, out of scope for this API layer).
    """
    return {
        "report": state.report.model_dump(mode="json") if state.report else None,
        "evidence": {
            evidence_id: evidence.model_dump(mode="json")
            for evidence_id, evidence in state.evidence.items()
        },
    }


def _run_graph_in_background(
    initial_state: InvestigationState, events: queue.Queue[_QueueItem]
) -> None:
    """Run the compiled graph to completion, pushing every event onto `events`.

    Runs on a worker thread (started by the route handler) so the blocking
    `graph.stream()` call never blocks the asyncio event loop.
    """
    try:
        graph = build_graph()
        final_values: dict[str, object] | None = None
        for mode, chunk in graph.stream(initial_state, stream_mode=["custom", "values"]):
            if mode == "custom":
                events.put(("trace", chunk))
            else:
                final_values = chunk  # type: ignore[assignment]
        events.put(("done", final_values))
    except Exception as exc:  # noqa: BLE001 - surfaced to the client, not swallowed
        logger.exception("rca stream: investigation failed")
        events.put(("error", str(exc)))


@router.post("/stream")
async def stream_rca(payload: RCAStreamRequest) -> EventSourceResponse:
    """Run one RCA investigation, streaming its trace live over SSE.

    Args:
        payload: The question, replay clock, and optional pre-scoped incident id.

    Returns:
        An SSE stream of `event: trace` messages (one per `TraceEvent`),
        ending in one `event: report` message with the final `RCAReport`
        (or `event: error` if the investigation failed).
    """
    incident = _resolve_incident(payload.incident_id, payload.as_of)
    initial_state = InvestigationState(
        request=RequestContext(question=payload.question, as_of=payload.as_of, incident=incident)
    )

    events: queue.Queue[_QueueItem] = queue.Queue()
    thread = threading.Thread(
        target=_run_graph_in_background, args=(initial_state, events), daemon=True
    )
    thread.start()

    async def event_generator() -> Any:
        global _last_completed_run

        while True:
            kind, data = await asyncio.to_thread(events.get)
            if kind == "trace":
                yield {"event": "trace", "data": json.dumps(data)}
            elif kind == "error":
                yield {"event": "error", "data": json.dumps({"message": data})}
                return
            else:  # done
                final_state = InvestigationState.model_validate(data)
                _last_completed_run = final_state
                yield {"event": "report", "data": json.dumps(_report_payload(final_state))}
                return

    return EventSourceResponse(event_generator(), sep=SSE_LINE_SEPARATOR)


@router.get("/cached", response_model=RCACachedRunsResponse)
async def list_cached_rca_runs() -> RCACachedRunsResponse:
    """List every saved run's name, for the "play a saved run" dropdown.

    Returns:
        Names sorted alphabetically (empty if `data/runs/` has nothing saved
        yet -- the UI disables "Play" and hints "Run an investigation, then
        Save as demo run" in that case).
    """
    if not _RUNS_DIR.exists():
        return RCACachedRunsResponse(names=[])
    names = sorted(p.stem for p in _RUNS_DIR.glob("*.json"))
    return RCACachedRunsResponse(names=names)


@router.get("/cached/{name}")
async def replay_cached_rca(name: str) -> EventSourceResponse:
    """Replay a saved run's trace with realistic inter-event timing (no LLM call).

    Args:
        name: The saved run's name, e.g. "hero" (file `data/runs/<name>.json`).

    Returns:
        The same SSE event shape as `POST /api/rca/stream`.

    Raises:
        HTTPException: 404 if no run is saved under `name`.
    """
    path = _RUNS_DIR / f"{name}.json"
    if not path.exists():
        raise HTTPException(status_code=404, detail=f"no saved run named {name!r}")
    state = InvestigationState.model_validate_json(path.read_text(encoding="utf-8"))

    async def event_generator() -> Any:
        previous_ts: datetime | None = None
        for event in state.trace:
            if previous_ts is not None:
                gap = (event.ts - previous_ts).total_seconds()
                gap = min(max(gap, CACHED_REPLAY_MIN_GAP_SECONDS), CACHED_REPLAY_MAX_GAP_SECONDS)
                await asyncio.sleep(gap)
            previous_ts = event.ts
            yield {"event": "trace", "data": event.model_dump_json()}
        yield {"event": "report", "data": json.dumps(_report_payload(state))}

    return EventSourceResponse(event_generator(), sep=SSE_LINE_SEPARATOR)


@router.post("/save", response_model=RCASaveResponse)
async def save_last_rca_run(payload: RCASaveRequest) -> RCASaveResponse:
    """Save the last completed `/stream` run under a short, memorable name.

    Args:
        payload: The name to save under, e.g. "hero".

    Returns:
        Where the run was saved.

    Raises:
        HTTPException: 409 if no run has completed yet this process.
    """
    if _last_completed_run is None:
        raise HTTPException(status_code=409, detail="no completed run to save yet")
    _RUNS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = _RUNS_DIR / f"{payload.name}.json"
    out_path.write_text(
        json.dumps(_last_completed_run.model_dump(mode="json"), indent=2), encoding="utf-8"
    )
    return RCASaveResponse(name=payload.name, path=str(out_path))
