"""`GET /api/clock` -- the replay clock's default and demo-moment presets.

Where this sits in the flow:
    nih.replay.clock (hand-curated demo moments) -> [this module] -> the
    portal's replay-clock picker (M7).
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter
from pydantic import BaseModel

from nih.config.settings import get_settings
from nih.replay.clock import DEMO_MOMENTS, DemoMoment, get_default_as_of

router = APIRouter(prefix="/api/clock", tags=["clock"])


class ClockResponse(BaseModel):
    """Response body for `GET /api/clock`."""

    default_as_of: datetime
    demo_moments: list[DemoMoment]


@router.get("", response_model=ClockResponse)
def get_clock() -> ClockResponse:
    """Return the default replay `as_of` plus every configured demo moment.

    Returns:
        The default replay clock and the fixed `DEMO_MOMENTS` list.
    """
    settings = get_settings()
    return ClockResponse(
        default_as_of=get_default_as_of(settings.replay_default_as_of),
        demo_moments=list(DEMO_MOMENTS),
    )
