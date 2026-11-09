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

import logging
import threading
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

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/overview", tags=["overview"])


class OverviewResponse(BaseModel):
    """Response body for `GET /api/overview`."""

    kpis: KpiSummary
    history: KpiHistory
    trend: list[TrendPoint]
    sites: list[SitePoint]


# Whole-response cache, keyed by (backend instance, as_of). The data is historical
# and replay-safe, so an Overview for a given as_of never changes. Without this,
# the Databricks backend took ~30 s per Overview load (the KPI sparklines re-run
# detection for 8 timestamps = dozens of sequential warehouse round trips; seen
# 9 Nov). `warm_overview_cache` (called at API startup) pre-fills the demo moments.
_OVERVIEW_CACHE: dict[tuple[int, datetime], OverviewResponse] = {}
_OVERVIEW_CACHE_LOCK = threading.Lock()


def warm_overview_cache(moments: list[datetime], backend: DataBackend) -> None:
    """Pre-compute the Overview for each demo moment (runs in a background thread)."""
    for as_of in moments:
        try:
            get_overview(as_of, backend)
            logger.info("overview cache warmed", extra={"as_of": as_of.isoformat()})
        except Exception:  # noqa: BLE001 - warm-up is best effort, never fatal
            logger.exception("overview warm-up failed for %s", as_of)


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
    cache_key = (id(backend), as_of)  # per backend instance: no leakage between test fixtures
    with _OVERVIEW_CACHE_LOCK:
        cached = _OVERVIEW_CACHE.get(cache_key)
    if cached is not None:
        return cached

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
    response = OverviewResponse(kpis=kpis, history=history, trend=trend, sites=sites)
    with _OVERVIEW_CACHE_LOCK:
        _OVERVIEW_CACHE[cache_key] = response
    return response
