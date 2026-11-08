"""Transport (CSR/link) KPI evidence tools.

Where this sits in the flow:
    nih_gold.fact_transport_5m -> [this module] -> transport_agent (LangGraph
    node, M5).

What it does:
    Provides read-only, as_of-safe functions for CSR/link-level utilisation
    and packet loss, a ring-vs-ring control-group comparison at comparable
    utilisation, and a "did this CSR carry this load before" historical
    lookup.

Key domain notes:
    - Every function here queries `fact_transport_5m` (CSR/link grain),
      never `fact_ring_transport_15m` -- the ring-level mart is
      traffic-weighted across every link on the ring and is explicitly
      documented (docs/data_dictionary_gold.md) as diluting a single CSR's
      fault severity to near-invisible (hero case: ~0.42% ring-level vs
      ~4% on the single affected CSR).
    - `pm_transport_5min`/`fact_transport_5m` has no arrival-time column, so
      `nih.tools.asof.transport_pm_filter` only checks `ts_local <= as_of`.
    - `loss_pct`/`util_out_pct` are already ratios in the source with no
      underlying counter to recompute them from (per the data dictionary),
      so averaging them across rows -- unlike the RAN KPIs in
      `nih.tools.network` -- is a documented, deliberate exception to the
      "never average percentages" rule.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from datetime import datetime
from typing import Literal, cast

import pandas as pd
from pydantic import BaseModel

from nih.config.constants import (
    DEFAULT_EVIDENCE_WINDOW_HOURS,
    DEGRADED_LOSS_FLOOR_PCT,
    RING_LOSS_DIVERGENCE_RATIO,
    UTIL_BAND_PP_DEFAULT,
)
from nih.data import dialect
from nih.data.base import DataBackend
from nih.data.errors import DataUnavailableError
from nih.data.factory import get_backend
from nih.tools import asof
from nih.tools.evidence import TimeWindow, ToolResult, empty_result_with_warning, make_evidence

logger = logging.getLogger(__name__)


class GetCsrTransportArgs(BaseModel):
    """Input schema for `get_csr_transport`."""

    node_ids: list[str]
    as_of: datetime
    window: TimeWindow | None = None


def get_csr_transport(
    node_ids: Sequence[str],
    as_of: datetime,
    window: TimeWindow | None = None,
    backend: DataBackend | None = None,
) -> ToolResult:
    """Max/p95 utilisation and loss per CSR over a window.

    Args:
        node_ids: CSR/link node ids, e.g. ["MKC021", "MKC022"].
        as_of: Replay clock; no data after this instant is read.
        window: Time range to cover; defaults to the 4 hours before `as_of`.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        A `ToolResult` with one `Evidence`, one row per node.
    """
    start = time.monotonic()
    backend = backend or get_backend()
    window = window or asof.default_window(as_of, DEFAULT_EVIDENCE_WINDOW_HOURS)

    where_nodes, node_params = dialect.in_clause("node_id", node_ids, "node")
    as_of_filter = asof.transport_pm_filter(as_of)
    sql = f"""
        SELECT
            node_id, ring_id,
            MAX(util_out_pct) AS max_util_out_pct,
            PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY util_out_pct) AS p95_util_out_pct,
            MAX(loss_pct) AS max_loss_pct,
            PERCENTILE_CONT(0.95) WITHIN GROUP (ORDER BY loss_pct) AS p95_loss_pct,
            AVG(loss_pct) AS mean_loss_pct
        FROM {backend.table("fact_transport_5m")}
        WHERE {where_nodes}
          AND ts_local BETWEEN :t0 AND :t1
          AND {as_of_filter.where_sql}
        GROUP BY node_id, ring_id
        ORDER BY node_id
    """
    params = {**node_params, "t0": window.start, "t1": window.end, **as_of_filter.params}

    try:
        df = backend.query(sql, params)
    except DataUnavailableError as exc:
        return empty_result_with_warning(str(exc))

    if df.empty:
        return empty_result_with_warning(
            f"no transport PM rows visible for {list(node_ids)} at {as_of}"
        )

    summary = (
        f"{len(node_ids)} CSR(s): max loss {df['max_loss_pct'].max():.2f}% at max util "
        f"{df['max_util_out_pct'].max():.1f}% over {window.start:%H:%M}-{window.end:%H:%M}"
    )
    evidence = make_evidence(
        evidence_id=f"get_csr_transport:{','.join(node_ids)}:{as_of.isoformat()}",
        tool_name="get_csr_transport",
        title=f"Transport KPIs for {', '.join(node_ids)}",
        summary=summary,
        df=df,
        source_tables=["fact_transport_5m"],
        as_of=as_of,
        time_window=window,
    )
    logger.info(
        "get_csr_transport complete",
        extra={
            "node_ids": node_ids,
            "as_of": as_of,
            "row_count": len(df),
            "duration_ms": round((time.monotonic() - start) * 1000, 1),
        },
    )
    return ToolResult(evidence=[evidence])


class CompareRingsArgs(BaseModel):
    """Input schema for `compare_rings`."""

    ring_a: str
    ring_b: str
    as_of: datetime
    window: TimeWindow | None = None
    util_band_pp: float = UTIL_BAND_PP_DEFAULT


def _ring_csr_rows(
    backend: DataBackend, ring_id: str, as_of: datetime, window: TimeWindow
) -> pd.DataFrame:
    """Fetch as_of-filtered per-CSR transport rows for one ring."""
    as_of_filter = asof.transport_pm_filter(as_of)
    sql = f"""
        SELECT node_id, ts_local, util_out_pct, loss_pct
        FROM {backend.table("fact_transport_5m")}
        WHERE ring_id = :ring_id
          AND ts_local BETWEEN :t0 AND :t1
          AND {as_of_filter.where_sql}
    """
    params = {
        "ring_id": ring_id,
        "t0": window.start,
        "t1": window.end,
        **as_of_filter.params,
    }
    return backend.query(sql, params)


def compare_rings(
    ring_a: str,
    ring_b: str,
    as_of: datetime,
    window: TimeWindow | None = None,
    util_band_pp: float = UTIL_BAND_PP_DEFAULT,
    backend: DataBackend | None = None,
) -> ToolResult:
    """Compare packet loss between two transport rings at comparable utilisation.

    Builds the hero's control-group argument: same load, different
    behaviour -> points to a router/software cause, not capacity.

    Step 1: pull as_of-filtered 5-min CSR rows for both rings in `window`.
    Step 2: restrict each ring's rows to its own high-utilisation regime
        (within `util_band_pp` of that ring's peak utilisation in the
        window) -- an "apples to apples at comparably high load" filter.
    Step 3: average loss within that band per ring (loss_pct has no
        underlying counter to recompute from -- see module docstring).
    Step 4: a loss ratio of at least `RING_LOSS_DIVERGENCE_RATIO` between
        the two rings, *and* the worse ring's mean loss at/above
        `DEGRADED_LOSS_FLOOR_PCT`, reads as "supports" a non-capacity,
        router-specific cause. The floor matters because a ratio alone can
        flag pure noise at tiny magnitudes (e.g. 0.003% vs 0.0005% is a 6x
        "divergence" that means nothing -- both rings are healthy).

    Args:
        ring_a: Ring under investigation, e.g. "R3".
        ring_b: Peer ring used as control, e.g. "R4".
        as_of: Replay clock; no data after this instant is read.
        window: Time range to cover; defaults to the 4 hours before `as_of`.
        util_band_pp: Percentage-point band below each ring's own peak
            utilisation to treat as "comparable load".
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        A `ToolResult` with one `Evidence` per ring, each with a verdict.
    """
    backend = backend or get_backend()
    window = window or asof.default_window(as_of, DEFAULT_EVIDENCE_WINDOW_HOURS)

    try:
        rows_a = _ring_csr_rows(backend, ring_a, as_of, window)
        rows_b = _ring_csr_rows(backend, ring_b, as_of, window)
    except DataUnavailableError as exc:
        return empty_result_with_warning(str(exc))

    if rows_a.empty or rows_b.empty:
        return empty_result_with_warning(
            f"no transport PM rows visible for ring {ring_a} or {ring_b} at {as_of}"
        )

    def _in_band(rows: pd.DataFrame) -> pd.DataFrame:
        peak = rows["util_out_pct"].max()
        return cast(pd.DataFrame, rows[rows["util_out_pct"] >= peak - util_band_pp])

    band_a = _in_band(rows_a)
    band_b = _in_band(rows_b)
    mean_loss_a = band_a["loss_pct"].mean()
    mean_loss_b = band_b["loss_pct"].mean()

    ratio = (mean_loss_a / mean_loss_b) if mean_loss_b > 0 else float("inf")
    inverse_ratio = (mean_loss_b / mean_loss_a) if mean_loss_a > 0 else float("inf")
    ratio_diverges = max(ratio, inverse_ratio) >= RING_LOSS_DIVERGENCE_RATIO
    worse_ring_is_degraded = max(mean_loss_a, mean_loss_b) >= DEGRADED_LOSS_FLOOR_PCT
    diverges = ratio_diverges and worse_ring_is_degraded
    verdict_a: Literal["supports", "neutral"] = "supports" if diverges else "neutral"

    evidence = [
        make_evidence(
            evidence_id=f"compare_rings:{ring_a}:{as_of.isoformat()}",
            tool_name="compare_rings",
            title=f"Ring {ring_a} loss at comparable utilisation",
            summary=(
                f"{ring_a}: mean loss {mean_loss_a:.3f}% at util >= "
                f"{band_a['util_out_pct'].min():.1f}% (peak {band_a['util_out_pct'].max():.1f}%)"
            ),
            df=band_a,
            source_tables=["fact_transport_5m"],
            as_of=as_of,
            time_window=window,
            verdict=verdict_a,
        ),
        make_evidence(
            evidence_id=f"compare_rings:{ring_b}:{as_of.isoformat()}",
            tool_name="compare_rings",
            title=f"Ring {ring_b} loss at comparable utilisation (control)",
            summary=(
                f"{ring_b}: mean loss {mean_loss_b:.3f}% at util >= "
                f"{band_b['util_out_pct'].min():.1f}% (peak {band_b['util_out_pct'].max():.1f}%)"
            ),
            df=band_b,
            source_tables=["fact_transport_5m"],
            as_of=as_of,
            time_window=window,
            verdict="neutral",
        ),
    ]
    return ToolResult(evidence=evidence)


class UtilisationHistoryArgs(BaseModel):
    """Input schema for `utilisation_history`."""

    node_ids: list[str]
    as_of: datetime
    window: TimeWindow


def utilisation_history(
    node_ids: Sequence[str],
    as_of: datetime,
    window: TimeWindow,
    backend: DataBackend | None = None,
) -> ToolResult:
    """Raw utilisation/loss time series for CSRs over an arbitrary window.

    Used to answer "did these CSRs carry this load before, and with what
    loss?" -- e.g. the hero's 17 Oct pre-upgrade baseline check. Unlike
    `get_csr_transport`, this returns the raw 5-min series, not aggregates.

    Args:
        node_ids: CSR/link node ids.
        as_of: Replay clock; no data after this instant is read (`window`
            may still refer to an earlier historical period).
        window: The (possibly historical) time range to cover.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        A `ToolResult` with one `Evidence` covering every requested node.
    """
    backend = backend or get_backend()
    where_nodes, node_params = dialect.in_clause("node_id", node_ids, "node")
    as_of_filter = asof.transport_pm_filter(as_of)
    sql = f"""
        SELECT node_id, ts_local, util_out_pct, loss_pct, out_queue_drops, in_crc_errors
        FROM {backend.table("fact_transport_5m")}
        WHERE {where_nodes}
          AND ts_local BETWEEN :t0 AND :t1
          AND {as_of_filter.where_sql}
        ORDER BY node_id, ts_local
    """
    params = {**node_params, "t0": window.start, "t1": window.end, **as_of_filter.params}

    try:
        df = backend.query(sql, params)
    except DataUnavailableError as exc:
        return empty_result_with_warning(str(exc))

    if df.empty:
        return empty_result_with_warning(
            f"no transport PM rows visible for {list(node_ids)} in {window.start}-{window.end}"
        )

    summary = (
        f"{len(node_ids)} CSR(s) on {window.start:%d %b}: max util "
        f"{df['util_out_pct'].max():.1f}%, max loss {df['loss_pct'].max():.3f}%"
    )
    evidence = make_evidence(
        evidence_id=f"utilisation_history:{','.join(node_ids)}:{window.start.isoformat()}",
        tool_name="utilisation_history",
        title=f"Utilisation history for {', '.join(node_ids)}",
        summary=summary,
        df=df,
        source_tables=["fact_transport_5m"],
        as_of=as_of,
        time_window=window,
    )
    return ToolResult(evidence=[evidence])
