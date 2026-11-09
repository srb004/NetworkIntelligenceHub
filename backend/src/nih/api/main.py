"""FastAPI application entrypoint.

Where this sits in the flow:
    uvicorn -> [this module: FastAPI app] -> nih.api.routers.* (M6 business
    endpoints) + GET /health.

What it does:
    Builds the FastAPI app, wires up logging at startup, enables CORS for the
    local Next.js dev server, mounts every M6 router, and exposes a minimal
    health check.

Key domain notes:
    - /health reports app name, environment, and data backend only -- never
      secrets (tokens, API keys) or Databricks/Power BI identifiers.
    - CORS is scoped to localhost:3000 (the Next.js dev server) only -- this
      is a local demo portal, not a public API.
"""

from __future__ import annotations

import logging
from importlib.metadata import PackageNotFoundError, version

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from nih.api.routers import ask, clock, incidents, kb, overview, powerbi, rca
from nih.config.logging import setup_logging
from nih.config.settings import get_settings

settings = get_settings()
setup_logging(settings.log_level)

logger = logging.getLogger(__name__)

app = FastAPI(title=settings.app_name)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(clock.router)
app.include_router(overview.router)
app.include_router(incidents.router)
app.include_router(rca.router)
app.include_router(ask.router)
app.include_router(kb.router)
app.include_router(powerbi.router)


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


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Report service liveness and non-secret configuration.

    Returns:
        The current app name, environment, data backend, and package version.
    """
    logger.info("health check requested")
    return HealthResponse(
        app_name=settings.app_name,
        app_env=settings.app_env.value,
        data_backend=settings.data_backend.value,
        version=_package_version(),
    )
