"""Topology and action-precondition evidence tools.

Where this sits in the flow:
    nih_gold.{dim_site,dim_cell,topology_edges} -> [this module] -> every
    domain agent (M5) that needs ring/site context, and the action_arbiter
    checking ACT-STEER-01's preconditions.

What it does:
    Provides read-only functions for ring membership, a site's full context
    (ring, CSR, uplink, provider, weather zone, power backup), and whether a
    cell's RAN neighbours have steering headroom.

Key domain notes:
    - `get_ring_members`/`get_site_context` read static inventory (always
      visible, no as_of row filter) but still take `as_of` to enrich each
      CSR with its point-in-time software build via
      `nih.tools.changes._csr_sw_asof_rows`.
    - `get_neighbors_with_headroom` directly implements ACT-STEER-01's
      precondition from qih_telecom_synthetic_v1/reference/action_catalog.csv
      ("Target neighbours PRB < 70% AND target sites' backhaul utilisation
      < 60% AND no open transport alarms on target CSRs") -- this is what
      lets the primary scenario's steering-rejected evidence ("MKC025/027 share the
      defective R3 ring") be a direct tool call.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Literal

import pandas as pd
from pydantic import BaseModel

from nih.config.constants import NEIGHBOR_HEADROOM_BACKHAUL_PCT, NEIGHBOR_HEADROOM_PRB_PCT
from nih.data import dialect
from nih.data.base import DataBackend
from nih.data.errors import DataUnavailableError
from nih.data.factory import get_backend
from nih.tools import asof
from nih.tools.changes import _csr_sw_asof_rows
from nih.tools.evidence import ToolResult, empty_result_with_warning, make_evidence

logger = logging.getLogger(__name__)


class GetRingMembersArgs(BaseModel):
    """Input schema for `get_ring_members`."""

    ring_id: str
    as_of: datetime


def get_ring_members(
    ring_id: str, as_of: datetime, backend: DataBackend | None = None
) -> ToolResult:
    """Every site on `ring_id`, with each site's CSR's current software build.

    Args:
        ring_id: Ring to list, e.g. "R3".
        as_of: Replay clock, used only to resolve each CSR's point-in-time
            software build (site/ring membership itself is static).
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        A `ToolResult` with one `Evidence` listing every member site.
    """
    backend = backend or get_backend()
    sql = f"""
        SELECT site_id, site_name, csr_id, weather_zone, power_backup, structure_type, site_class
        FROM {backend.table("dim_site")}
        WHERE ring_id = :ring_id
        ORDER BY site_id
    """
    try:
        sites = backend.query(sql, {"ring_id": ring_id})
    except DataUnavailableError as exc:
        return empty_result_with_warning(str(exc))

    if sites.empty:
        return empty_result_with_warning(f"no sites found on ring {ring_id}")

    csr_ids = sorted(sites["csr_id"].dropna().unique())
    if csr_ids:
        sw_state = _csr_sw_asof_rows(backend, as_of, node_ids=csr_ids)
        sw_lookup = (
            sw_state.set_index("node_id")["sw_build"]
            if not sw_state.empty
            else pd.Series(dtype=object)
        )
        sites = sites.assign(csr_sw_build=sites["csr_id"].map(sw_lookup))

    summary = f"Ring {ring_id}: {len(sites)} site(s), {len(csr_ids)} CSR(s)"
    evidence = make_evidence(
        evidence_id=f"get_ring_members:{ring_id}:{as_of.isoformat()}",
        tool_name="get_ring_members",
        title=f"Members of ring {ring_id}",
        summary=summary,
        df=sites,
        source_tables=["dim_site", "inventory_sw_history"],
        as_of=as_of,
        query_id="Q13",
    )
    return ToolResult(evidence=[evidence])


class GetSiteContextArgs(BaseModel):
    """Input schema for `get_site_context`."""

    site_id: str
    as_of: datetime


def get_site_context(
    site_id: str, as_of: datetime, backend: DataBackend | None = None
) -> ToolResult:
    """A site's ring, CSR (+ current build), uplink, provider, weather zone, power backup.

    Args:
        site_id: Site to describe.
        as_of: Replay clock, used only to resolve the CSR's point-in-time
            software build.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        A `ToolResult` with two `Evidence` items: the site's own attributes,
        and its CSR's uplink topology (one row per link).
    """
    backend = backend or get_backend()
    site_sql = f"""
        SELECT site_id, site_name, ring_id, csr_id, area_name, weather_zone,
               power_backup, structure_type, site_class, latitude, longitude
        FROM {backend.table("dim_site")}
        WHERE site_id = :site_id
    """
    try:
        site_df = backend.query(site_sql, {"site_id": site_id})
    except DataUnavailableError as exc:
        return empty_result_with_warning(str(exc))

    if site_df.empty:
        return empty_result_with_warning(f"no site found with id {site_id}")

    csr_id = site_df.iloc[0]["csr_id"]
    if csr_id:
        sw_state = _csr_sw_asof_rows(backend, as_of, node_ids=[csr_id])
        if not sw_state.empty:
            site_df = site_df.assign(csr_sw_build=sw_state.iloc[0]["sw_build"])

    uplink_sql = f"""
        SELECT link_id, link_type, a_node, a_node_type, z_node, z_node_type,
               medium, port_speed_mbps, shaped_rate_mbps, circuit_id, circuit_provider,
               topology_note
        FROM {backend.table("topology_edges")}
        WHERE a_node = :csr_id OR z_node = :csr_id
    """
    uplinks = backend.query(uplink_sql, {"csr_id": csr_id}) if csr_id else pd.DataFrame()

    evidence = [
        make_evidence(
            evidence_id=f"get_site_context:info:{site_id}:{as_of.isoformat()}",
            tool_name="get_site_context",
            title=f"Site context for {site_id}",
            summary=f"{site_id}: ring {site_df.iloc[0]['ring_id']}, CSR {csr_id}",
            df=site_df,
            source_tables=["dim_site", "inventory_sw_history"],
            as_of=as_of,
        ),
    ]
    if not uplinks.empty:
        evidence.append(
            make_evidence(
                evidence_id=f"get_site_context:uplinks:{site_id}:{as_of.isoformat()}",
                tool_name="get_site_context",
                title=f"Uplink topology for {site_id}'s CSR ({csr_id})",
                summary=f"{csr_id}: {len(uplinks)} uplink(s)",
                df=uplinks,
                source_tables=["topology_edges"],
                as_of=as_of,
                query_id="Q18",
            )
        )
    return ToolResult(evidence=evidence)


class GetNeighborsWithHeadroomArgs(BaseModel):
    """Input schema for `get_neighbors_with_headroom`. Exactly one of `cell_id`/`site_id` is set."""

    cell_id: str | None = None
    site_id: str | None = None
    as_of: datetime


def _neighbor_cell_ids(backend: DataBackend, cell_id: str | None, site_id: str | None) -> list[str]:
    """Resolve the distinct RAN neighbour cell ids of `cell_id`, or of every cell at `site_id`."""
    if cell_id:
        sql = f"""
            SELECT DISTINCT target_cell_id
            FROM {backend.table("inventory_cell_neighbors")}
            WHERE source_cell_id = :cell_id
        """
        params: dict[str, object] = {"cell_id": cell_id}
    else:
        sql = f"""
            SELECT DISTINCT n.target_cell_id
            FROM {backend.table("inventory_cell_neighbors")} n
            JOIN {backend.table("dim_cell")} c ON n.source_cell_id = c.cell_id
            WHERE c.site_id = :site_id
        """
        params = {"site_id": site_id}
    df = backend.query(sql, params)
    return sorted(df["target_cell_id"].unique()) if not df.empty else []


def get_neighbors_with_headroom(
    as_of: datetime,
    cell_id: str | None = None,
    site_id: str | None = None,
    backend: DataBackend | None = None,
) -> ToolResult:
    """Whether a cell's (or a site's cells') RAN neighbours have ACT-STEER-01 headroom.

    Implements all three ACT-STEER-01 preconditions in one evidence call:
    neighbour PRB utilisation, the neighbour's serving CSR's backhaul
    utilisation, and whether that CSR has an open transport alarm.

    Args:
        as_of: Replay clock; no data after this instant is read.
        cell_id: Find the RAN neighbours of this one cell. Mutually
            exclusive with `site_id`.
        site_id: Find the RAN neighbours of every cell at this site.
            Mutually exclusive with `cell_id`.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        A `ToolResult` with one `Evidence`, one row per neighbour cell, each
        with a `has_headroom` flag.

    Raises:
        ValueError: If neither or both of `cell_id`/`site_id` are given.
    """
    backend = backend or get_backend()

    if bool(cell_id) == bool(site_id):
        raise ValueError("get_neighbors_with_headroom requires exactly one of cell_id or site_id")

    neighbor_ids = _neighbor_cell_ids(backend, cell_id, site_id)
    if not neighbor_ids:
        return empty_result_with_warning(f"no RAN neighbours found for {cell_id or site_id}")

    # Step 1: latest as_of-visible PRB utilisation per neighbour cell.
    cell_clause, cell_params = dialect.in_clause("cell_id", neighbor_ids, "cell")
    pm_filter = asof.cell_pm_filter(as_of)
    prb_window_start = as_of - timedelta(hours=1)
    prb_sql = f"""
        SELECT cell_id, site_id, ts_local, prb_util_dl_pct
        FROM {backend.table("pm_cell_15min")}
        WHERE {cell_clause}
          AND ts_local BETWEEN :t0 AND :as_of
          AND {pm_filter.where_sql}
    """
    prb_params = {**cell_params, "t0": prb_window_start, **pm_filter.params}
    prb_df = backend.query(prb_sql, prb_params)
    latest_prb = (
        prb_df.sort_values("ts_local").groupby("cell_id").last().reset_index()
        if not prb_df.empty
        else pd.DataFrame(columns=["cell_id", "site_id", "prb_util_dl_pct"])
    )

    # Step 2: each neighbour's serving CSR, via dim_site.
    site_ids = sorted(latest_prb["site_id"].dropna().unique()) if not latest_prb.empty else []
    csr_lookup = pd.DataFrame(columns=["site_id", "csr_id"])
    if site_ids:
        site_clause, site_params = dialect.in_clause("site_id", site_ids, "site")
        csr_sql = f"""
            SELECT site_id, csr_id FROM {backend.table("dim_site")} WHERE {site_clause}
        """
        csr_lookup = backend.query(csr_sql, site_params)

    merged = latest_prb.merge(csr_lookup, on="site_id", how="left")

    # Step 3: backhaul utilisation on each neighbour's CSR, recent window.
    csr_ids = sorted(merged["csr_id"].dropna().unique())
    backhaul_lookup = pd.DataFrame(columns=["node_id", "backhaul_util_pct"])
    alarm_nodes: set[str] = set()
    if csr_ids:
        node_clause, node_params = dialect.in_clause("node_id", csr_ids, "node")
        transport_filter = asof.transport_pm_filter(as_of)
        bh_sql = f"""
            SELECT node_id, MAX(util_out_pct) AS backhaul_util_pct
            FROM {backend.table("fact_transport_5m")}
            WHERE {node_clause}
              AND ts_local BETWEEN :t0 AND :as_of
              AND {transport_filter.where_sql}
            GROUP BY node_id
        """
        bh_params = {**node_params, "t0": prb_window_start, **transport_filter.params}
        backhaul_lookup = backend.query(bh_sql, bh_params)

        alarms_filter = asof.alarms_filter(asof.as_of_to_utc(as_of))
        alarm_node_clause, alarm_node_params = dialect.in_clause("ne_id", csr_ids, "node")
        alarm_sql = f"""
            SELECT DISTINCT ne_id
            FROM {backend.table("fact_alarms")}
            WHERE {alarm_node_clause}
              AND {alarms_filter.where_sql}
              AND (cleared_time_utc IS NULL OR cleared_time_utc > :as_of_utc)
        """
        alarm_params = {**alarm_node_params, **alarms_filter.params}
        alarm_df = backend.query(alarm_sql, alarm_params)
        alarm_nodes = set(alarm_df["ne_id"]) if not alarm_df.empty else set()

    merged = merged.merge(
        backhaul_lookup.rename(columns={"node_id": "csr_id"}), on="csr_id", how="left"
    )
    merged["open_transport_alarm"] = merged["csr_id"].isin(alarm_nodes)
    merged["has_headroom"] = (
        (merged["prb_util_dl_pct"] < NEIGHBOR_HEADROOM_PRB_PCT)
        & (merged["backhaul_util_pct"] < NEIGHBOR_HEADROOM_BACKHAUL_PCT)
        & (~merged["open_transport_alarm"])
    )

    scope_desc = cell_id or site_id
    with_headroom = int(merged["has_headroom"].sum())
    summary = (
        f"neighbours of {scope_desc}: {with_headroom}/{len(merged)} have steering headroom "
        f"(PRB<{NEIGHBOR_HEADROOM_PRB_PCT:.0f}%, backhaul<{NEIGHBOR_HEADROOM_BACKHAUL_PCT:.0f}%, "
        "no open transport alarm)"
    )
    verdict: Literal["supports", "neutral"] = "supports" if with_headroom == 0 else "neutral"
    evidence = make_evidence(
        evidence_id=f"get_neighbors_with_headroom:{scope_desc}:{as_of.isoformat()}",
        tool_name="get_neighbors_with_headroom",
        title=f"Steering headroom for {scope_desc}'s neighbours",
        summary=summary,
        df=merged,
        source_tables=[
            "inventory_cell_neighbors",
            "pm_cell_15min",
            "fact_transport_5m",
            "fact_alarms",
        ],
        as_of=as_of,
        verdict=verdict,
    )
    return ToolResult(evidence=[evidence])
