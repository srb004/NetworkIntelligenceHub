"""FastAPI application entrypoint.

Where this sits in the flow:
    uvicorn -> [this module: FastAPI app] -> route handlers (today: GET /health).

What it does:
    Builds the FastAPI app, wires up logging at startup, and exposes a minimal
    health check. Business endpoints (/incidents, /rca/run, /ask, ...) are added
    in later milestones (see docs/02_architecture.md).

Key domain notes:
    - /health reports app name, environment, and data backend only -- never
      secrets (tokens, API keys) or Databricks/Power BI identifiers.
"""

from __future__ import annotations

import logging
from importlib.metadata import PackageNotFoundError, version

from fastapi import FastAPI
from pydantic import BaseModel

from nih.config.logging import setup_logging
from nih.config.settings import get_settings

settings = get_settings()
setup_logging(settings.log_level)

logger = logging.getLogger(__name__)

app = FastAPI(title=settings.app_name)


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
