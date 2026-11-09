"""`GET /api/powerbi/config` -- the Power BI secure-embed URL, if configured.

Where this sits in the flow:
    nih.config.settings (NIH_POWERBI_EMBED_URL) -> [this module] -> the
    portal's BI Dashboards page (M7/M8).

Key domain notes:
    - No Aad token is minted here: "secure embed for your organization" means
      the presenter signs into Power BI themselves (PPU account) inside the
      iframe -- this endpoint only plumbs through the report URL, never a
      credential.
"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from nih.config.settings import get_settings

router = APIRouter(prefix="/api/powerbi", tags=["powerbi"])


class PowerBIConfigResponse(BaseModel):
    """Response body for `GET /api/powerbi/config`."""

    embed_url: str | None


@router.get("/config", response_model=PowerBIConfigResponse)
def get_powerbi_config() -> PowerBIConfigResponse:
    """Return the configured Power BI secure-embed URL, or `None` if unset.

    Returns:
        `PowerBIConfigResponse` with `embed_url=None` until M8 configures
        `NIH_POWERBI_EMBED_URL` for a real report.
    """
    return PowerBIConfigResponse(embed_url=get_settings().powerbi_embed_url)
