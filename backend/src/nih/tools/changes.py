"""Change-management and software-state evidence tools.

Where this sits in the flow:
    nih_gold.fact_changes / nih_silver.inventory_sw_history ->
    [this module] -> change_agent (LangGraph node, M5).

What it does:
    Provides read-only, as_of-safe functions for recent network changes, and
    the portable reimplementation of the Databricks-only
    `fn_csr_sw_asof(as_of)` UC function (point-in-time CSR software build).

Key domain notes:
    - `_csr_sw_asof_rows` is the ONE place that joins `inventory_sw_history`
      to `inventory_transport_nodes`, and it selects only
      `node_id, site_id, ring_id, vendor, model` from the latter -- never
      `sw_build_end_of_period`, the end-of-period leakage trap documented in
      docs/data_dictionary_gold.md. `get_sw_footprint` and `get_sw_state`
      both call it, so there is exactly one portable reimplementation of the
      UC function to keep in sync.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Sequence
from datetime import datetime, timedelta

import pandas as pd
from pydantic import BaseModel

from nih.config.constants import DEFAULT_CHANGES_LOOKBACK_DAYS
from nih.data import dialect
from nih.data.base import DataBackend
from nih.data.errors import DataUnavailableError
from nih.data.factory import get_backend
from nih.tools import asof
from nih.tools.evidence import ToolResult, empty_result_with_warning, make_evidence

logger = logging.getLogger(__name__)


def _csr_sw_asof_rows(
    backend: DataBackend,
    as_of: datetime,
    sw_build: str | None = None,
    node_ids: Sequence[str] | None = None,
) -> pd.DataFrame:
    """Portable reimplementation of `nih_gold.fn_csr_sw_asof(as_of)`.

    Args:
        backend: Data backend to query.
        as_of: Replay clock.
        sw_build: Restrict to CSRs currently on this build, if given.
        node_ids: Restrict to these CSR node ids, if given.

    Returns:
        One row per CSR whose software build was active at `as_of`, with
        columns `node_id, site_id, ring_id, sw_build, effective_from_local,
        change_id`. Never includes `sw_build_end_of_period`.
    """
    extra_clauses = []
    params: dict[str, object] = {}

    if sw_build is not None:
        extra_clauses.append("h.sw_build = :sw_build")
        params["sw_build"] = sw_build
    if node_ids:
        node_clause, node_params = dialect.in_clause("h.node_id", node_ids, "node")
        extra_clauses.append(node_clause)
        params.update(node_params)

    extra_sql = "".join(f" AND {clause}" for clause in extra_clauses)
    visibility = asof.sw_history_filter(as_of, table_alias="h.")
    sql = f"""
        SELECT h.node_id, n.site_id, n.ring_id, h.sw_build, h.effective_from_local, h.change_id
        FROM {backend.table("inventory_sw_history")} h
        JOIN {backend.table("inventory_transport_nodes")} n ON h.node_id = n.node_id
        WHERE n.node_type = 'CSR'
          AND {visibility.where_sql}
          {extra_sql}
        ORDER BY h.node_id
    """
    params.update(visibility.params)
    return backend.query(sql, params)


class GetSwFootprintArgs(BaseModel):
    """Input schema for `get_sw_footprint`."""

    sw_build: str
    as_of: datetime


def get_sw_footprint(
    sw_build: str, as_of: datetime, backend: DataBackend | None = None
) -> ToolResult:
    """Every CSR currently running `sw_build` as of `as_of`.

    Answers "which other routers run this build?" (Q01) -- used to establish
    the primary scenario's blast radius (12 Riverside East CSRs + 2 Northgate pilots on
    7.5.0).

    Args:
        sw_build: Software build string, e.g. "7.5.0".
        as_of: Replay clock; no data after this instant is read.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        A `ToolResult` with one `Evidence` listing every matching CSR.
    """
    start = time.monotonic()
    backend = backend or get_backend()

    try:
        df = _csr_sw_asof_rows(backend, as_of, sw_build=sw_build)
    except DataUnavailableError as exc:
        return empty_result_with_warning(str(exc))

    if df.empty:
        return empty_result_with_warning(f"no CSRs found on build {sw_build} at {as_of}")

    rings = sorted(df["ring_id"].dropna().unique())
    summary = f"{len(df)} CSR(s) on build {sw_build} at {as_of}: rings {', '.join(rings)}"
    evidence = make_evidence(
        evidence_id=f"get_sw_footprint:{sw_build}:{as_of.isoformat()}",
        tool_name="get_sw_footprint",
        title=f"CSRs on build {sw_build}",
        summary=summary,
        df=df,
        source_tables=["inventory_sw_history", "inventory_transport_nodes"],
        as_of=as_of,
        query_id="Q01",
    )
    logger.info(
        "get_sw_footprint complete",
        extra={
            "sw_build": sw_build,
            "as_of": as_of,
            "row_count": len(df),
            "duration_ms": round((time.monotonic() - start) * 1000, 1),
        },
    )
    return ToolResult(evidence=[evidence])


class GetSwStateArgs(BaseModel):
    """Input schema for `get_sw_state`."""

    node_ids: list[str]
    as_of: datetime


def get_sw_state(
    node_ids: Sequence[str], as_of: datetime, backend: DataBackend | None = None
) -> ToolResult:
    """The software build active on each of `node_ids` as of `as_of`.

    Flips correctly in both directions: a rollout visible once its
    `effective_from` arrives, and a later rollback visible once *its*
    `effective_from` arrives (and never before either).

    Args:
        node_ids: CSR node ids.
        as_of: Replay clock; no data after this instant is read.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        A `ToolResult` with one `Evidence` listing each node's active build.
    """
    backend = backend or get_backend()

    try:
        df = _csr_sw_asof_rows(backend, as_of, node_ids=node_ids)
    except DataUnavailableError as exc:
        return empty_result_with_warning(str(exc))

    if df.empty:
        return empty_result_with_warning(
            f"no software state visible for {list(node_ids)} at {as_of}"
        )

    builds = ", ".join(f"{row.node_id}={row.sw_build}" for row in df.itertuples())
    evidence = make_evidence(
        evidence_id=f"get_sw_state:{','.join(node_ids)}:{as_of.isoformat()}",
        tool_name="get_sw_state",
        title=f"Software state for {', '.join(node_ids)}",
        summary=f"At {as_of}: {builds}",
        df=df,
        source_tables=["inventory_sw_history", "inventory_transport_nodes"],
        as_of=as_of,
    )
    return ToolResult(evidence=[evidence])


_CHANGE_COLUMNS_SQL = """
    change_id, target_type, target_id, site_id, ring_id, change_type, domain, summary,
    risk, status, implementer_group, mop_doc_id, rollback_plan,
    planned_start_local, planned_end_local, actual_start_local, actual_end_local
"""


class GetRecentChangesArgs(BaseModel):
    """Input schema for `get_recent_changes`. Exactly one of `site_ids`/`ring_ids` is set."""

    site_ids: list[str] | None = None
    ring_ids: list[str] | None = None
    as_of: datetime
    lookback_days: int = DEFAULT_CHANGES_LOOKBACK_DAYS


def get_recent_changes(
    as_of: datetime,
    site_ids: Sequence[str] | None = None,
    ring_ids: Sequence[str] | None = None,
    lookback_days: int = DEFAULT_CHANGES_LOOKBACK_DAYS,
    backend: DataBackend | None = None,
) -> ToolResult:
    """Changes started (or planned) on these sites/rings in the lookback window.

    Reproduces the primary scenario exclusion exactly: a change whose planned start is
    still in the future relative to `as_of` is excluded entirely, not shown
    as "planned" -- see `nih.tools.asof.changes_filter`.

    Args:
        as_of: Replay clock; no data after this instant is read.
        site_ids: Restrict to changes targeting these sites. Mutually
            exclusive with `ring_ids`.
        ring_ids: Restrict to changes targeting these rings. Mutually
            exclusive with `site_ids`.
        lookback_days: How many days before `as_of` to look back.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        A `ToolResult` with one `Evidence` of matching changes.

    Raises:
        ValueError: If neither or both of `site_ids`/`ring_ids` are given.
    """
    backend = backend or get_backend()

    if bool(site_ids) == bool(ring_ids):
        raise ValueError("get_recent_changes requires exactly one of site_ids or ring_ids")

    if site_ids:
        scope_clause, scope_params = dialect.in_clause("site_id", site_ids, "site")
        scope_desc = f"sites {', '.join(site_ids)}"
    else:
        assert ring_ids is not None
        scope_clause, scope_params = dialect.in_clause("ring_id", ring_ids, "ring")
        scope_desc = f"rings {', '.join(ring_ids)}"

    lookback_start = as_of - timedelta(days=lookback_days)
    visibility = asof.changes_filter(as_of)
    sql = f"""
        SELECT {_CHANGE_COLUMNS_SQL}
        FROM {backend.table("fact_changes")}
        WHERE {scope_clause}
          AND ({visibility.where_sql})
          AND COALESCE(actual_start_local, planned_start_local) >= :lookback_start
        ORDER BY COALESCE(actual_start_local, planned_start_local)
    """
    params = {**scope_params, "lookback_start": lookback_start, **visibility.params}

    try:
        df = backend.query(sql, params)
    except DataUnavailableError as exc:
        return empty_result_with_warning(str(exc))

    df = asof.mask_change_future_fields(df, as_of)

    if df.empty:
        return empty_result_with_warning(
            f"no changes visible for {scope_desc} in the last {lookback_days}d before {as_of}"
        )

    summary = f"{scope_desc}: {len(df)} change(s) in the last {lookback_days}d before {as_of}"
    evidence = make_evidence(
        evidence_id=f"get_recent_changes:{scope_desc}:{as_of.isoformat()}",
        tool_name="get_recent_changes",
        title=f"Recent changes on {scope_desc}",
        summary=summary,
        df=df,
        source_tables=["fact_changes"],
        as_of=as_of,
        query_id="Q02",
    )
    return ToolResult(evidence=[evidence])
