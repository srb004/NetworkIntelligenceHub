"""`GET /api/incidents` -- candidate incidents, detected and clustered live.

Where this sits in the flow:
    nih.tools.detect (detect_anomalies -> group_incidents) -> [this module]
    -> the portal's Overview incidents table (M7), each row's "Investigate"
    button opening Root Cause AI pre-filled with that `incident_id`.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from nih.api.deps import get_data_backend
from nih.data.base import DataBackend
from nih.tools.detect import CandidateIncident, detect_anomalies, group_incidents

router = APIRouter(prefix="/api/incidents", tags=["incidents"])


class IncidentsResponse(BaseModel):
    """Response body for `GET /api/incidents`."""

    incidents: list[CandidateIncident]
    informational: list[dict[str, object]]


@router.get("", response_model=IncidentsResponse)
def get_incidents(
    as_of: datetime, backend: DataBackend = Depends(get_data_backend)
) -> IncidentsResponse:
    """Detect and cluster every candidate incident visible at `as_of`.

    Args:
        as_of: Replay clock; no data after this instant is read.
        backend: Data backend (test-overridable via FastAPI `Depends`).

    Returns:
        Real candidate incidents plus "informational, not an incident" rings.
    """
    anomalies = detect_anomalies(as_of, backend=backend)
    incidents, informational = group_incidents(anomalies, as_of, backend=backend)
    return IncidentsResponse(incidents=incidents, informational=informational)
