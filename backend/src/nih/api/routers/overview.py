"""`GET /api/overview` -- KPI cards, 24h trend series, and site map points.

Where this sits in the flow:
    nih.tools.{detect,overview} -> [this module] -> the portal's Overview
    page (M7).

Key domain notes:
    - `open_incidents`/`root_cause_groups` are computed once here (via
      `detect_anomalies`/`group_incidents`) and passed into
      `overview.get_kpi_summary` rather than recomputed there, so this route
      and `GET /api/incidents` always agree on the same incident count.
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from nih.api.deps import get_data_backend
from nih.data.base import DataBackend
from nih.tools.detect import detect_anomalies, group_incidents
from nih.tools.overview import KpiHistory, KpiSummary, SitePoint, TrendPoint, get_kpi_summary
from nih.tools.overview import get_kpi_history as _get_kpi_history
from nih.tools.overview import get_site_points as _get_site_points
from nih.tools.overview import get_trend_series as _get_trend_series

router = APIRouter(prefix="/api/overview", tags=["overview"])


class OverviewResponse(BaseModel):
    """Response body for `GET /api/overview`."""

    kpis: KpiSummary
    history: KpiHistory
    trend: list[TrendPoint]
    sites: list[SitePoint]


@router.get("", response_model=OverviewResponse)
def get_overview(
    as_of: datetime, backend: DataBackend = Depends(get_data_backend)
) -> OverviewResponse:
    """Build the Overview page's KPI cards, trend chart, and site map.

    Args:
        as_of: Replay clock; no data after this instant is read.
        backend: Data backend (test-overridable via FastAPI `Depends`).

    Returns:
        KPI cards, per-KPI sparkline/delta history, a 24h drop%/loss% trend
        series, and per-site map points.
    """
    anomalies = detect_anomalies(as_of, backend=backend)
    incidents, _informational = group_incidents(anomalies, as_of, backend=backend)
    open_incidents = len(incidents)
    # "Root-cause groups" is the same count today (one candidate incident ==
    # one eventual root-cause investigation) -- surfaced separately so the UI
    # can show "N alarms -> M root-cause groups" without the two numbers
    # silently drifting apart if that 1:1 relationship ever changes.
    root_cause_groups = open_incidents

    kpis = get_kpi_summary(as_of, open_incidents, root_cause_groups, backend=backend)
    history = _get_kpi_history(as_of, backend=backend)
    trend = _get_trend_series(as_of, backend=backend)
    sites = _get_site_points(as_of, backend=backend)
    return OverviewResponse(kpis=kpis, history=history, trend=trend, sites=sites)
