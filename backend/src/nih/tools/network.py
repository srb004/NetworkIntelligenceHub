"""RAN (cell/site) KPI evidence tools.

Where this sits in the flow:
    nih_silver.pm_cell_15min -> [this module] -> ran_agent (LangGraph node, M5).

What it does:
    Provides read-only, as_of-safe functions returning RAN KPIs (RRC setup
    success, session drop rate, handover success, throughput, latency, PRB
    utilisation) at cell and site grain, plus a same-hour-prior-week /
    prior-event baseline comparison.

Key domain notes:
    - Reads `nih_silver.pm_cell_15min` directly, not `nih_gold.fact_cell_kpi_15m`
      -- the gold fact table does not carry `file_received_ts_local` forward
      (confirmed against docs/data_dictionary_gold.md's column list), so only
      the silver table can enforce the cell-PM late-arrival leakage rule
      (`nih.tools.asof.cell_pm_filter`).
    - Rate KPIs (RRC setup, drop rate, HO success) are always recomputed from
      summed counters, never trusted from -- or averaged across -- any
      precomputed percentage column (coding-standards rule; matches how gold
      itself computes these).
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from datetime import datetime
from typing import Literal

import pandas as pd
from pydantic import BaseModel

from nih.config.constants import DEFAULT_KPI_WINDOW_HOURS
from nih.data import dialect
from nih.data.base import DataBackend
from nih.data.errors import DataUnavailableError
from nih.data.factory import get_backend
from nih.tools import asof
from nih.tools.evidence import TimeWindow, ToolResult, empty_result_with_warning, make_evidence

logger = logging.getLogger(__name__)

_SITE_KPI_COLUMNS_SQL = """
    SUM(rrc_conn_succ) AS rrc_conn_succ,
    SUM(rrc_conn_att) AS rrc_conn_att,
    CASE WHEN SUM(rrc_conn_att) > 0
         THEN SUM(rrc_conn_succ) * 100.0 / SUM(rrc_conn_att) ELSE NULL END AS rrc_setup_sr_pct,
    SUM(sess_rel_abnormal) AS sess_rel_abnormal,
    SUM(sess_rel_total) AS sess_rel_total,
    CASE WHEN SUM(sess_rel_total) > 0
         THEN SUM(sess_rel_abnormal) * 100.0 / SUM(sess_rel_total)
         ELSE NULL END AS sess_drop_rate_pct,
    SUM(ho_succ) AS ho_succ,
    SUM(ho_att) AS ho_att,
    CASE WHEN SUM(ho_att) > 0
         THEN SUM(ho_succ) * 100.0 / SUM(ho_att) ELSE NULL END AS ho_sr_pct,
    CASE WHEN SUM(dl_volume_gb) > 0
         THEN SUM(dl_volume_gb * dl_user_thp_mbps) / SUM(dl_volume_gb)
         ELSE NULL END AS dl_user_thp_mbps,
    CASE WHEN SUM(avg_active_users) > 0
         THEN SUM(user_plane_latency_ms * avg_active_users) / SUM(avg_active_users)
         ELSE NULL END AS user_plane_latency_ms,
    SUM(dl_volume_gb) AS dl_volume_gb,
    AVG(prb_util_dl_pct) AS prb_util_dl_pct,
    SUM(avg_active_users) AS avg_active_users
"""


def _site_kpi_rows(
    backend: DataBackend, site_ids: Sequence[str], as_of: datetime, window: TimeWindow
) -> pd.DataFrame:
    """Aggregate `pm_cell_15min` to site x 15-min, counters-then-ratios, as_of-filtered."""
    where_sites, site_params = dialect.in_clause("site_id", site_ids, "site")
    as_of_filter = asof.cell_pm_filter(as_of)
    sql = f"""
        SELECT ts_local, site_id, {_SITE_KPI_COLUMNS_SQL}
        FROM {backend.table("pm_cell_15min")}
        WHERE {where_sites}
          AND ts_local BETWEEN :t0 AND :t1
          AND {as_of_filter.where_sql}
        GROUP BY ts_local, site_id
        ORDER BY ts_local, site_id
    """
    params = {**site_params, "t0": window.start, "t1": window.end, **as_of_filter.params}
    return backend.query(sql, params)


class GetSiteKpisArgs(BaseModel):
    """Input schema for `get_site_kpis`."""

    site_ids: list[str]
    as_of: datetime
    window: TimeWindow | None = None


def get_site_kpis(
    site_ids: Sequence[str],
    as_of: datetime,
    window: TimeWindow | None = None,
    backend: DataBackend | None = None,
) -> ToolResult:
    """Site-level RAN KPIs, counter-aggregated across every cell at each site.

    Args:
        site_ids: One or more site ids, e.g. ["MKC021", "MKC022"].
        as_of: Replay clock; no data after this instant is read.
        window: Time range to cover; defaults to the hour before `as_of`.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        A `ToolResult` with one `Evidence` covering every requested site.
    """
    start = time.monotonic()
    backend = backend or get_backend()
    window = window or asof.default_window(as_of, DEFAULT_KPI_WINDOW_HOURS)

    try:
        df = _site_kpi_rows(backend, site_ids, as_of, window)
    except DataUnavailableError as exc:
        logger.warning("get_site_kpis: no data", extra={"site_ids": site_ids, "as_of": as_of})
        return empty_result_with_warning(str(exc))

    if df.empty:
        return empty_result_with_warning(
            f"no cell PM rows visible for sites {list(site_ids)} at {as_of}"
        )

    max_drop = df["sess_drop_rate_pct"].max()
    max_util = df["prb_util_dl_pct"].max()
    summary = (
        f"{len(site_ids)} site(s): max drop rate {max_drop:.2f}% at max PRB util "
        f"{max_util:.1f}% over {window.start:%H:%M}-{window.end:%H:%M}"
    )
    evidence = make_evidence(
        evidence_id=f"get_site_kpis:{','.join(site_ids)}:{as_of.isoformat()}",
        tool_name="get_site_kpis",
        title=f"Site KPIs for {', '.join(site_ids)}",
        summary=summary,
        df=df,
        source_tables=["pm_cell_15min"],
        as_of=as_of,
        time_window=window,
    )
    logger.info(
        "get_site_kpis complete",
        extra={
            "site_ids": site_ids,
            "as_of": as_of,
            "row_count": len(df),
            "duration_ms": round((time.monotonic() - start) * 1000, 1),
        },
    )
    return ToolResult(evidence=[evidence])


class GetCellKpisArgs(BaseModel):
    """Input schema for `get_cell_kpis`. Exactly one of `cell_ids`/`site_ids` is set."""

    cell_ids: list[str] | None = None
    site_ids: list[str] | None = None
    as_of: datetime
    window: TimeWindow | None = None


def get_cell_kpis(
    as_of: datetime,
    cell_ids: Sequence[str] | None = None,
    site_ids: Sequence[str] | None = None,
    window: TimeWindow | None = None,
    backend: DataBackend | None = None,
) -> ToolResult:
    """Cell-level RAN KPIs, one row per cell per 15-min interval.

    Args:
        as_of: Replay clock; no data after this instant is read.
        cell_ids: Specific cells to fetch. Mutually exclusive with `site_ids`.
        site_ids: Fetch every cell at these sites. Mutually exclusive with
            `cell_ids`.
        window: Time range to cover; defaults to the hour before `as_of`.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        A `ToolResult` with one `Evidence` per requested cell/site selection.

    Raises:
        ValueError: If neither or both of `cell_ids`/`site_ids` are given.
    """
    start = time.monotonic()
    backend = backend or get_backend()
    window = window or asof.default_window(as_of, DEFAULT_KPI_WINDOW_HOURS)

    if bool(cell_ids) == bool(site_ids):
        raise ValueError("get_cell_kpis requires exactly one of cell_ids or site_ids")

    if cell_ids:
        id_clause, id_params = dialect.in_clause("cell_id", cell_ids, "cell")
        selector_desc = f"cells {', '.join(cell_ids)}"
    else:
        assert site_ids is not None
        id_clause, id_params = dialect.in_clause("site_id", site_ids, "site")
        selector_desc = f"sites {', '.join(site_ids)}"

    as_of_filter = asof.cell_pm_filter(as_of)
    sql = f"""
        SELECT
            ts_local, cell_id, site_id, technology,
            rrc_conn_succ, rrc_conn_att,
            CASE WHEN rrc_conn_att > 0
                 THEN rrc_conn_succ * 100.0 / rrc_conn_att ELSE NULL END AS rrc_setup_sr_pct,
            sess_rel_abnormal, sess_rel_total,
            CASE WHEN sess_rel_total > 0
                 THEN sess_rel_abnormal * 100.0 / sess_rel_total
                 ELSE NULL END AS sess_drop_rate_pct,
            prb_util_dl_pct, dl_volume_gb, avg_active_users, dl_user_thp_mbps,
            user_plane_latency_ms, ho_succ, ho_att,
            CASE WHEN ho_att > 0
                 THEN ho_succ * 100.0 / ho_att ELSE NULL END AS ho_sr_pct,
            ul_noise_rise_db, cell_avail_pct
        FROM {backend.table("pm_cell_15min")}
        WHERE {id_clause}
          AND ts_local BETWEEN :t0 AND :t1
          AND {as_of_filter.where_sql}
        ORDER BY ts_local, cell_id
    """
    params = {**id_params, "t0": window.start, "t1": window.end, **as_of_filter.params}

    try:
        df = backend.query(sql, params)
    except DataUnavailableError as exc:
        return empty_result_with_warning(str(exc))

    if df.empty:
        return empty_result_with_warning(f"no cell PM rows visible for {selector_desc} at {as_of}")

    max_drop = df["sess_drop_rate_pct"].max()
    max_util = df["prb_util_dl_pct"].max()
    summary = (
        f"{selector_desc}: max drop rate {max_drop:.2f}%, max PRB util {max_util:.1f}% "
        f"over {window.start:%H:%M}-{window.end:%H:%M}"
    )
    evidence = make_evidence(
        evidence_id=f"get_cell_kpis:{selector_desc}:{as_of.isoformat()}",
        tool_name="get_cell_kpis",
        title=f"Cell KPIs for {selector_desc}",
        summary=summary,
        df=df,
        source_tables=["pm_cell_15min"],
        as_of=as_of,
        time_window=window,
    )
    logger.info(
        "get_cell_kpis complete",
        extra={
            "selector": selector_desc,
            "as_of": as_of,
            "row_count": len(df),
            "duration_ms": round((time.monotonic() - start) * 1000, 1),
        },
    )
    return ToolResult(evidence=[evidence])


class GetKpiBaselineArgs(BaseModel):
    """Input schema for `get_kpi_baseline`."""

    site_ids: list[str]
    as_of: datetime
    compare_to: Literal["same_hour_prev_week", "prev_event"] = "same_hour_prev_week"
    window_hours: float = DEFAULT_KPI_WINDOW_HOURS


def _find_prior_event_window(
    backend: DataBackend, site_ids: Sequence[str], as_of: datetime
) -> TimeWindow | None:
    """Return the most recent fully-completed event window at `site_ids` before `as_of`."""
    where_sites, site_params = dialect.in_clause("site_id", site_ids, "site")
    sql = f"""
        SELECT DISTINCT start_local, end_local
        FROM {backend.table("fact_events_context")}
        WHERE {where_sites} AND end_local < :as_of
        ORDER BY start_local DESC
        LIMIT 1
    """
    df = backend.query(sql, {**site_params, "as_of": as_of})
    if df.empty:
        return None
    row = df.iloc[0]
    return TimeWindow(start=row["start_local"], end=row["end_local"])


def get_kpi_baseline(
    site_ids: Sequence[str],
    as_of: datetime,
    compare_to: Literal["same_hour_prev_week", "prev_event"] = "same_hour_prev_week",
    window_hours: float = DEFAULT_KPI_WINDOW_HOURS,
    backend: DataBackend | None = None,
) -> ToolResult:
    """Compare current site KPIs to a same-hour-prior-week or prior-event baseline.

    Args:
        site_ids: Sites to compare.
        as_of: Replay clock; defines the "current" window's end.
        compare_to: "same_hour_prev_week" (current window shifted back 7
            days) or "prev_event" (the most recent fully-completed event at
            these sites before `as_of`).
        window_hours: Width of the "current" window, ending at `as_of`.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        A `ToolResult` with two `Evidence` items: "current" and "baseline".
        If `compare_to="prev_event"` and no prior event is found, returns an
        empty result with a warning instead of raising.
    """
    backend = backend or get_backend()
    current_window = asof.default_window(as_of, window_hours)

    if compare_to == "same_hour_prev_week":
        from datetime import timedelta

        baseline_window = TimeWindow(
            start=current_window.start - timedelta(days=7),
            end=current_window.end - timedelta(days=7),
        )
    else:
        found = _find_prior_event_window(backend, site_ids, as_of)
        if found is None:
            return empty_result_with_warning(
                f"no prior completed event found at sites {list(site_ids)} before {as_of}"
            )
        baseline_window = found

    try:
        current_df = _site_kpi_rows(backend, site_ids, as_of, current_window)
        baseline_df = _site_kpi_rows(backend, site_ids, baseline_window.end, baseline_window)
    except DataUnavailableError as exc:
        return empty_result_with_warning(str(exc))

    current_drop = current_df["sess_drop_rate_pct"].max() if not current_df.empty else None
    baseline_drop = baseline_df["sess_drop_rate_pct"].max() if not baseline_df.empty else None

    evidence = [
        make_evidence(
            evidence_id=f"get_kpi_baseline:current:{','.join(site_ids)}:{as_of.isoformat()}",
            tool_name="get_kpi_baseline",
            title=f"Current KPIs for {', '.join(site_ids)}",
            summary=f"Current max drop rate {current_drop:.2f}%"
            if current_drop is not None
            else "No current data",
            df=current_df,
            source_tables=["pm_cell_15min"],
            as_of=as_of,
            time_window=current_window,
        ),
        make_evidence(
            evidence_id=f"get_kpi_baseline:baseline:{','.join(site_ids)}:{as_of.isoformat()}",
            tool_name="get_kpi_baseline",
            title=f"Baseline ({compare_to}) KPIs for {', '.join(site_ids)}",
            summary=f"Baseline max drop rate {baseline_drop:.2f}%"
            if baseline_drop is not None
            else "No baseline data",
            df=baseline_df,
            source_tables=["pm_cell_15min"],
            as_of=as_of,
            time_window=baseline_window,
        ),
    ]
    return ToolResult(evidence=evidence)
