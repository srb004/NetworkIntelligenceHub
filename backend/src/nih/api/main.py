"""FastAPI application entrypoint.

Where this sits in the flow:
    uvicorn -> [this module: FastAPI app] -> nih.api.routers.* (M6 business
    endpoints) + GET /health.

What it does:
    Builds the FastAPI app, wires up logging at startup, enables CORS for the
    local Next.js dev server, mounts every M6 router, and exposes a minimal
    health check.

Key domain notes:
    - /health reports app name, environment, data backend, and a bare
      `llm_reachable` boolean (ASK2) only -- never secrets (tokens, API
      keys), provider error text, or Databricks/Power BI identifiers.
    - CORS is scoped to localhost:3000 (the Next.js dev server) only -- this
      is a local demo portal, not a public API.
    - An unhandled exception (e.g. a bad LLM call) is raised past
      `CORSMiddleware` straight to Starlette's outer `ServerErrorMiddleware`,
      which builds its 500 response *outside* `CORSMiddleware` -- so without
      `_ErrorCorsMiddleware` below, a backend bug reaches the browser with no
      `Access-Control-Allow-Origin` header and shows only "Failed to fetch",
      hiding the real error text.
"""

from __future__ import annotations

import logging
import os
import threading
from importlib.metadata import PackageNotFoundError, version

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from nih.api.deps import get_data_backend
from nih.api.routers import ask, clock, incidents, kb, overview, powerbi, rca
from nih.config.logging import setup_logging
from nih.config.settings import get_settings
from nih.llm.factory import check_llm_reachable
from nih.replay.clock import DEMO_MOMENTS

settings = get_settings()
setup_logging(settings.log_level)

logger = logging.getLogger(__name__)

_ALLOWED_ORIGINS = {"http://localhost:3000"}


class _ErrorCorsMiddleware:
    """Guarantee every response -- including an unhandled 500 -- carries CORS headers.

    Plain ASGI (not `BaseHTTPMiddleware`, which buffers/replays the response
    body and would break `/api/rca/stream`'s SSE streaming): only intercepts
    an exception that escapes before any response has started, so an
    in-flight stream is never touched. Placed outside `CORSMiddleware` (added
    after it below) so this still runs for exceptions `CORSMiddleware` itself
    never gets a chance to see.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = False

        async def send_wrapper(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                started = True
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        except Exception as exc:  # noqa: BLE001 - last-resort boundary, re-surfaced as JSON
            if started:
                raise
            logger.exception("unhandled API error", extra={"path": scope.get("path")})
            origin = next((v.decode() for k, v in scope.get("headers", []) if k == b"origin"), None)
            headers = {}
            if origin in _ALLOWED_ORIGINS:
                headers = {"Access-Control-Allow-Origin": origin, "Vary": "Origin"}
            response = JSONResponse(status_code=500, content={"detail": str(exc)}, headers=headers)
            await response(scope, receive, send)


app = FastAPI(title=settings.app_name)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(_ALLOWED_ORIGINS),
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(_ErrorCorsMiddleware)

app.include_router(clock.router)
app.include_router(overview.router)
app.include_router(incidents.router)
app.include_router(rca.router)
app.include_router(ask.router)
app.include_router(kb.router)
app.include_router(powerbi.router)


@app.on_event("startup")
def _warm_overview_cache() -> None:
    """Pre-compute the Overview for every demo moment in a background thread.

    On the Databricks backend an uncached Overview costs ~30 s of warehouse round
    trips (see routers/overview.py). Warming the demo moments at startup means the
    presenter's clicks are instant. Daemon thread: never blocks or fails startup.
    """
    if os.environ.get("NIH_SKIP_WARMUP") == "1":  # tests / quick restarts
        return
    moments = [m.as_of for m in DEMO_MOMENTS]
    threading.Thread(
        target=overview.warm_overview_cache,
        args=(moments, get_data_backend()),
        name="overview-warmup",
        daemon=True,
    ).start()


def _package_version() -> str:
    """Return the installed `nih` package version, or "0.0.0" if unavailable.

    Falls back gracefully when running from a source checkout that hasn't been
    installed as a distribution (e.g. a fresh `uv sync` without a build step).

    Returns:
        The package version string.
    """
    try:
        return version("nih")
    except PackageNotFoundError:
        return "0.0.0"


class HealthResponse(BaseModel):
    """Response body for GET /health."""

    app_name: str
    app_env: str
    data_backend: str
    version: str
    llm_reachable: bool


@app.get("/health", response_model=HealthResponse)
async def health() -> HealthResponse:
    """Report service liveness, non-secret configuration, and LLM reachability.

    `llm_reachable` lets the portal show an honest "Offline -- replay mode"
    badge (ASK2) -- saved-run replay and BM25-only knowledge search both work
    regardless of this value, since neither calls the chat model.

    Returns:
        The current app name, environment, data backend, package version,
        and whether the configured LLM provider answered a cheap
        reachability probe.
    """
    logger.info("health check requested")
    llm_reachable = await check_llm_reachable(settings)
    return HealthResponse(
        app_name=settings.app_name,
        app_env=settings.app_env.value,
        data_backend=settings.data_backend.value,
        version=_package_version(),
        llm_reachable=llm_reachable,
    )
