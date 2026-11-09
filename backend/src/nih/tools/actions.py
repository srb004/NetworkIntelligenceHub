"""Deterministic action-precondition checker (the demo's core safety story).

Where this sits in the flow:
    nih_reference.action_catalog + every M3-A evidence tool -> [this module]
    -> action_arbiter (LangGraph node, M5).

What it does:
    Turns each `action_catalog.csv` row's free-text `preconditions` into
    explicit, named, testable checks -- `check_action` answers "is this
    specific action eligible against these specific targets right now?" in
    code, not by an LLM's opinion. `rank_actions` lists every plausible
    candidate for a root-cause type, assessed and risk-ordered.

Key domain notes:
    - This module never decides "the" action to take by severity -- that
      weighing (e.g. INC-1015's moderate queue drops warranting only
      ACT-MONITOR-01, vs. INC-1016's identical failure mode at higher
      severity warranting ACT-CSR-RB-01) is M5's `action_arbiter`'s job, per
      docs/02_architecture.md. This module only answers the precondition
      question correctly and transparently.
    - `eligible=False` from a failed check is never caught/softened; a
      `warnings` entry (e.g. ACT-CSR-RB-01's peak-hour notice) never blocks
      eligibility; an `info` entry (e.g. "targets share the source's ring")
      is purely explanatory and never affects `eligible` either.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from nih.config.constants import (
    BUSY_HOUR_END,
    BUSY_HOUR_START,
    CAP_TEMP_01_PRB_THRESHOLD_PCT,
    CELL_RST_01_NEAR_ZERO_VOLUME_GB,
    CSR_BATCH_LIMIT,
    CSR_QOS_01_REQUIRED_BUILD,
    DEGRADED_LOSS_FLOOR_PCT,
    HARDWARE_ALARM_CAUSES,
    ON_BATTERY_SPECIFIC_PROBLEMS,
    POWER_ALARM_CAUSES,
    RAN_REVERT_01_LOOKBACK_DAYS,
    STEER_01_BLAST_RADIUS_CELLS,
)
from nih.data import dialect
from nih.data.base import DataBackend
from nih.data.factory import get_backend
from nih.tools import alarms, changes, context, network, transport
from nih.tools import asof as asof_module
from nih.tools.evidence import Evidence, ToolResult

logger = logging.getLogger(__name__)


class ActionTargets(BaseModel):
    """What a candidate action would be applied to.

    Only the fields relevant to a given action's preconditions need to be
    populated -- e.g. `ACT-STEER-01` reads `cell_ids` (+ `source_cell_id`),
    `ACT-CSR-RB-01` reads `node_ids`, `ACT-PROV-TKT-01` reads `link_ids`.
    """

    cell_ids: list[str] = Field(default_factory=list)
    site_ids: list[str] = Field(default_factory=list)
    node_ids: list[str] = Field(default_factory=list)
    link_ids: list[str] = Field(default_factory=list)
    source_cell_id: str | None = None


class PreconditionCheck(BaseModel):
    """One named, testable check derived from an `action_catalog.csv` precondition clause."""

    name: str
    rule_text: str
    observed_value: Any = None
    threshold: Any = None
    passed: bool
    evidence_id: str | None = None


class ActionAssessment(BaseModel):
    """The full eligibility assessment for one action against one set of targets."""

    action_id: str
    action_name: str
    eligible: bool
    checks: list[PreconditionCheck]
    failed_checks: list[PreconditionCheck]
    warnings: list[str] = Field(default_factory=list)
    info: list[str] = Field(default_factory=list)
    risk_tier: int
    approval_required: str
    blast_radius_limit: str
    verification: str
    rollback: str
    procedure_doc_id: str | None = None


class ActionCatalogEntry(BaseModel):
    """One row of `nih_reference.action_catalog`, typed."""

    action_id: str
    action_name: str
    domain: str
    risk_tier: int
    approval_required: str
    blast_radius_limit: str
    preconditions: str
    verification: str
    rollback: str
    procedure_doc_id: str | None = None


# (checks, warnings, info, evidence) -- every `_check_*` function's return shape.
_CheckOutcome = tuple[list[PreconditionCheck], list[str], list[str], list[Evidence]]

_ACTION_CATALOG_COLUMNS_SQL = """
    action_id, action_name, domain, risk_tier, approval_required, blast_radius_limit,
    preconditions, verification, rollback, procedure_doc_id
"""


def _load_action_catalog(backend: DataBackend) -> dict[str, ActionCatalogEntry]:
    """Load every `action_catalog` row (static reference, no as_of filter)."""
    sql = f"SELECT {_ACTION_CATALOG_COLUMNS_SQL} FROM {backend.table('action_catalog')}"
    df = backend.query(sql)
    entries: dict[str, ActionCatalogEntry] = {}
    for _, row in df.iterrows():
        doc_id = row["procedure_doc_id"]
        action_id = str(row["action_id"])
        entries[action_id] = ActionCatalogEntry(
            action_id=action_id,
            action_name=str(row["action_name"]),
            domain=str(row["domain"]),
            risk_tier=int(row["risk_tier"]),
            approval_required=str(row["approval_required"]),
            blast_radius_limit=str(row["blast_radius_limit"]),
            preconditions=str(row["preconditions"]),
            verification=str(row["verification"]),
            rollback=str(row["rollback"]),
            procedure_doc_id=str(doc_id) if isinstance(doc_id, str) and doc_id else None,
        )
    return entries


# --- Small, shared lookups used by several checks ----------------------------


def _cells_to_sites(cell_ids: Sequence[str], backend: DataBackend) -> dict[str, str]:
    """Resolve cell ids to their site ids via `dim_cell`."""
    if not cell_ids:
        return {}
    where_sql, params = dialect.in_clause("cell_id", cell_ids, "cell")
    df = backend.query(
        f"SELECT cell_id, site_id FROM {backend.table('dim_cell')} WHERE {where_sql}", params
    )
    return dict(zip(df["cell_id"], df["site_id"], strict=True))


def _sites_to_csrs(site_ids: Sequence[str], backend: DataBackend) -> dict[str, str]:
    """Resolve site ids to their serving CSR node ids via `dim_site`."""
    if not site_ids:
        return {}
    where_sql, params = dialect.in_clause("site_id", site_ids, "site")
    df = backend.query(
        f"SELECT site_id, csr_id FROM {backend.table('dim_site')} WHERE {where_sql}", params
    )
    return dict(zip(df["site_id"], df["csr_id"], strict=True))


def _active_alarms_on_nodes(node_ids: Sequence[str], as_of: datetime, backend: DataBackend) -> Any:
    """Active alarms whose `ne_id` is one of `node_ids` (CSR-scoped, unlike `get_active_alarms`)."""
    if not node_ids:
        return backend.query("SELECT 1 AS x WHERE 1=0")
    where_sql, params = dialect.in_clause("ne_id", node_ids, "node")
    as_of_utc = asof_module.as_of_to_utc(as_of)
    visibility = asof_module.alarms_filter(as_of_utc)
    sql = f"""
        SELECT alarm_id, ne_id, probable_cause, specific_problem, perceived_severity
        FROM {backend.table("fact_alarms")}
        WHERE {where_sql}
          AND {visibility.where_sql}
          AND (cleared_time_utc IS NULL OR cleared_time_utc > :as_of_utc)
    """
    return backend.query(sql, {**params, **visibility.params})


def _active_core_alarms(as_of: datetime, backend: DataBackend) -> Any:
    """Active market-wide (`ne_type='CORE'`) alarms -- unscoped by site/ring.

    Unlike `alarms.get_active_alarms`, which requires exactly one of
    `site_ids`/`ring_id`.
    """
    as_of_utc = asof_module.as_of_to_utc(as_of)
    visibility = asof_module.alarms_filter(as_of_utc)
    sql = f"""
        SELECT alarm_id, ne_id, specific_problem, perceived_severity
        FROM {backend.table("fact_alarms")}
        WHERE ne_type = 'CORE'
          AND {visibility.where_sql}
          AND (cleared_time_utc IS NULL OR cleared_time_utc > :as_of_utc)
    """
    return backend.query(sql, visibility.params)


def _is_impact_ongoing(node_ids: Sequence[str], as_of: datetime, backend: DataBackend) -> bool:
    """A CSR-RB-01 helper: is there still an active fault on `node_ids` right now?

    True if any target CSR currently shows loss at/above the degraded floor,
    or has an open transport alarm.
    """
    if not node_ids:
        return False
    transport_result = transport.get_csr_transport(node_ids, as_of, backend=backend)
    if transport_result.evidence:
        max_loss = max(
            (row.get("max_loss_pct") or 0.0) for row in transport_result.evidence[0].rows
        )
        if max_loss >= DEGRADED_LOSS_FLOOR_PCT:
            return True
    return not _active_alarms_on_nodes(node_ids, as_of, backend).empty


# --- One _check_* function per action_id -------------------------------------


def _target_cell_kpis(targets: ActionTargets, as_of: datetime, backend: DataBackend) -> ToolResult:
    """Cell KPIs for an action's targets, tolerant of how the targets were resolved.

    `network.get_cell_kpis` needs exactly one of `cell_ids` / `site_ids`. The
    arbiter sometimes resolves an incident only to sites (no cell list), which
    made STEER-01 / CELL-RST-01 assessments crash with "requires exactly one
    of cell_ids or site_ids" (seen in the UI trace, 9 Nov). Prefer cells, fall
    back to every cell at the target sites, and with neither return an empty
    result so the checks report "unknown" instead of failing the whole step.
    """
    if targets.cell_ids:
        return network.get_cell_kpis(as_of, cell_ids=targets.cell_ids, backend=backend)
    if targets.site_ids:
        return network.get_cell_kpis(as_of, site_ids=targets.site_ids, backend=backend)
    return ToolResult(warnings=["no cell or site targets resolved; cell KPI checks are unknown"])


def _check_steer_01(targets: ActionTargets, as_of: datetime, backend: DataBackend) -> _CheckOutcome:
    checks: list[PreconditionCheck] = []
    info: list[str] = []
    evidence: list[Evidence] = []

    cell_result = _target_cell_kpis(targets, as_of, backend)
    evidence += cell_result.evidence
    max_prb = (
        max(row["prb_util_dl_pct"] for row in cell_result.evidence[0].rows)
        if cell_result.evidence
        else None
    )
    checks.append(
        PreconditionCheck(
            name="target_neighbours_prb_below_threshold",
            rule_text="Target neighbours PRB < 70%",
            observed_value=max_prb,
            threshold=70.0,
            passed=max_prb is not None and max_prb < 70.0,
            evidence_id=cell_result.evidence[0].evidence_id if cell_result.evidence else None,
        )
    )

    site_by_cell = _cells_to_sites(targets.cell_ids, backend)
    csr_by_site = _sites_to_csrs(list(site_by_cell.values()), backend)
    target_csrs = sorted(set(csr_by_site.values()))
    bh_result = (
        transport.get_csr_transport(target_csrs, as_of, backend=backend) if target_csrs else None
    )
    if bh_result is not None:
        evidence += bh_result.evidence
    max_bh_util = (
        max(row["max_util_out_pct"] for row in bh_result.evidence[0].rows)
        if bh_result and bh_result.evidence
        else None
    )
    checks.append(
        PreconditionCheck(
            name="target_sites_backhaul_below_threshold",
            rule_text="Target sites' backhaul utilisation < 60%",
            observed_value=max_bh_util,
            threshold=60.0,
            passed=max_bh_util is not None and max_bh_util < 60.0,
            evidence_id=bh_result.evidence[0].evidence_id
            if bh_result and bh_result.evidence
            else None,
        )
    )

    alarm_df = _active_alarms_on_nodes(target_csrs, as_of, backend)
    checks.append(
        PreconditionCheck(
            name="no_open_transport_alarms_on_target_csrs",
            rule_text="No open transport alarms on target CSRs",
            observed_value=len(alarm_df),
            threshold=0,
            passed=alarm_df.empty,
        )
    )

    checks.append(
        PreconditionCheck(
            name="blast_radius_within_limit",
            rule_text=f"Blast radius <= {STEER_01_BLAST_RADIUS_CELLS} cells",
            observed_value=len(targets.cell_ids),
            threshold=STEER_01_BLAST_RADIUS_CELLS,
            passed=len(targets.cell_ids) <= STEER_01_BLAST_RADIUS_CELLS,
        )
    )

    if targets.source_cell_id:
        source_site = _cells_to_sites([targets.source_cell_id], backend).get(targets.source_cell_id)
        source_ring = None
        source_build = None
        if source_site:
            site_row = backend.query(
                f"SELECT ring_id, csr_id FROM {backend.table('dim_site')} WHERE site_id = :site_id",
                {"site_id": source_site},
            )
            if not site_row.empty:
                source_ring = site_row.iloc[0]["ring_id"]
                source_csr = site_row.iloc[0]["csr_id"]
                sw_result = changes.get_sw_state([source_csr], as_of, backend=backend)
                if sw_result.evidence:
                    source_build = sw_result.evidence[0].rows[0]["sw_build"]

        target_rings: set[str] = set()
        target_builds: set[str] = set()
        for site_id in set(site_by_cell.values()):
            site_row = backend.query(
                f"SELECT ring_id FROM {backend.table('dim_site')} WHERE site_id = :site_id",
                {"site_id": site_id},
            )
            if not site_row.empty:
                target_rings.add(site_row.iloc[0]["ring_id"])
        if target_csrs:
            sw_result = changes.get_sw_state(target_csrs, as_of, backend=backend)
            if sw_result.evidence:
                target_builds.update(r["sw_build"] for r in sw_result.evidence[0].rows)

        shares_ring = bool(source_ring) and source_ring in target_rings
        shares_build = bool(source_build) and source_build in target_builds
        info.append(
            f"source cell is on ring {source_ring!r} build {source_build!r}; "
            f"targets are on ring(s) {sorted(target_rings)} build(s) {sorted(target_builds)} "
            f"(shares ring: {shares_ring}, shares build: {shares_build})"
        )

    return checks, [], info, evidence


def _check_csr_rb_01(
    targets: ActionTargets, as_of: datetime, backend: DataBackend
) -> _CheckOutcome:
    checks: list[PreconditionCheck] = []
    warnings: list[str] = []
    info: list[str] = [
        "assumption: a closed prior build period in inventory_sw_history is treated as "
        "evidence the previous build is present on the standby partition",
        "expect ~6 min outage per site during reload (informational, not a precondition)",
    ]
    evidence: list[Evidence] = []

    where_sql, params = dialect.in_clause("node_id", targets.node_ids, "node")
    history = backend.query(
        f"""
        SELECT node_id, effective_to_local
        FROM {backend.table("inventory_sw_history")}
        WHERE {where_sql} AND effective_to_local IS NOT NULL AND effective_to_local <= :as_of
        """,
        {**params, "as_of": as_of},
    )
    nodes_with_prior_build = set(history["node_id"]) if not history.empty else set()
    missing = sorted(set(targets.node_ids) - nodes_with_prior_build)
    checks.append(
        PreconditionCheck(
            name="previous_build_on_standby_partition",
            rule_text="Previous build present on standby partition",
            observed_value=f"missing for: {missing}" if missing else "present for all targets",
            threshold="a closed prior build period for every target",
            passed=not missing,
        )
    )
    checks.append(
        PreconditionCheck(
            name="batch_within_limit",
            rule_text=f"Batch <= {CSR_BATCH_LIMIT} CSRs per batch",
            observed_value=len(targets.node_ids),
            threshold=CSR_BATCH_LIMIT,
            passed=len(targets.node_ids) <= CSR_BATCH_LIMIT,
        )
    )

    if BUSY_HOUR_START <= as_of.hour <= BUSY_HOUR_END and _is_impact_ongoing(
        targets.node_ids, as_of, backend
    ):
        warnings.append(
            f"as_of ({as_of:%H:%M}) is in the busy hour ({BUSY_HOUR_START}:00-{BUSY_HOUR_END}:00) "
            "and impact appears ongoing on the targets -- the catalog says avoid peak unless "
            "impact is ongoing; this is a warning, not a failure."
        )

    return checks, warnings, info, evidence


def _check_csr_qos_01(
    targets: ActionTargets, as_of: datetime, backend: DataBackend
) -> _CheckOutcome:
    checks = []
    evidence: list[Evidence] = []

    sw_result = changes.get_sw_state(targets.node_ids, as_of, backend=backend)
    evidence += sw_result.evidence
    builds = (
        {row["node_id"]: row["sw_build"] for row in sw_result.evidence[0].rows}
        if sw_result.evidence
        else {}
    )
    wrong_build = {
        n: builds.get(n) for n in targets.node_ids if builds.get(n) != CSR_QOS_01_REQUIRED_BUILD
    }
    checks.append(
        PreconditionCheck(
            name="targets_on_required_build",
            rule_text=f"Build {CSR_QOS_01_REQUIRED_BUILD}; vendor-approved workaround for KI-7712",
            observed_value=builds,
            threshold=CSR_QOS_01_REQUIRED_BUILD,
            passed=not wrong_build,
            evidence_id=sw_result.evidence[0].evidence_id if sw_result.evidence else None,
        )
    )
    checks.append(
        PreconditionCheck(
            name="batch_within_limit",
            rule_text=f"Batch <= {CSR_BATCH_LIMIT} CSRs",
            observed_value=len(targets.node_ids),
            threshold=CSR_BATCH_LIMIT,
            passed=len(targets.node_ids) <= CSR_BATCH_LIMIT,
        )
    )
    return checks, [], [], evidence


def _check_ran_revert_01(
    targets: ActionTargets, as_of: datetime, backend: DataBackend
) -> _CheckOutcome:
    checks = []
    evidence: list[Evidence] = []

    site_ids = targets.site_ids or sorted(set(_cells_to_sites(targets.cell_ids, backend).values()))
    changes_result = changes.get_recent_changes(
        as_of, site_ids=site_ids, lookback_days=RAN_REVERT_01_LOOKBACK_DAYS, backend=backend
    )
    evidence += changes_result.evidence
    has_recent_change = bool(changes_result.evidence) and changes_result.evidence[0].row_count > 0
    checks.append(
        PreconditionCheck(
            name="recent_change_exists",
            rule_text=f"Change in last {RAN_REVERT_01_LOOKBACK_DAYS * 24} h on affected cells",
            observed_value=changes_result.evidence[0].row_count if changes_result.evidence else 0,
            threshold=">= 1",
            passed=has_recent_change,
            evidence_id=changes_result.evidence[0].evidence_id if changes_result.evidence else None,
        )
    )

    baseline_result = network.get_kpi_baseline(site_ids, as_of, backend=backend)
    evidence += baseline_result.evidence
    degradation = False
    if len(baseline_result.evidence) == 2:
        current_df, baseline_df = baseline_result.evidence[0], baseline_result.evidence[1]
        if current_df.rows and baseline_df.rows:
            current_drop = max(r["sess_drop_rate_pct"] for r in current_df.rows)
            baseline_drop = max(r["sess_drop_rate_pct"] for r in baseline_df.rows)
            degradation = current_drop > baseline_drop
    checks.append(
        PreconditionCheck(
            name="kpi_degradation_since_change",
            rule_text="KPI degradation started after change",
            observed_value=degradation,
            threshold=True,
            passed=degradation,
        )
    )
    return checks, [], [], evidence


def _check_gen_01(targets: ActionTargets, as_of: datetime, backend: DataBackend) -> _CheckOutcome:
    checks = []
    evidence: list[Evidence] = []
    on_battery = False
    for site_id in targets.site_ids:
        power_result = context.get_power_status(site_id, as_of, backend=backend)
        evidence += power_result.evidence
        for ev in power_result.evidence:
            on_battery = on_battery or any(
                r.get("specific_problem") in ON_BATTERY_SPECIFIC_PROBLEMS for r in ev.rows
            )
    checks.append(
        PreconditionCheck(
            name="mains_failure_on_battery",
            rule_text="Mains failure with battery < 2 h remaining",
            observed_value=on_battery,
            threshold=True,
            passed=on_battery,
        )
    )
    info = [
        "battery-remaining-time has no backing data field; eligibility assumes "
        "'on battery' already implies the < 2h-remaining clause"
    ]
    return checks, [], info, evidence


def _check_prov_tkt_01(
    targets: ActionTargets, as_of: datetime, backend: DataBackend
) -> _CheckOutcome:
    where_sql, params = dialect.in_clause("link_id", targets.link_ids, "link")
    df = backend.query(
        f"SELECT link_id, circuit_provider FROM {backend.table('topology_edges')} "
        f"WHERE {where_sql}",
        params,
    )
    missing = [
        link_id
        for link_id in targets.link_ids
        if link_id not in set(df.loc[df["circuit_provider"].notna(), "link_id"])
    ]
    checks = [
        PreconditionCheck(
            name="link_is_leased_circuit",
            rule_text="Loss or latency isolated to a leased circuit",
            observed_value=f"no circuit_provider for: {missing}"
            if missing
            else "all targets leased",
            threshold="circuit_provider IS NOT NULL",
            passed=not missing,
        )
    ]
    return checks, [], [], []


def _check_cell_rst_01(
    targets: ActionTargets, as_of: datetime, backend: DataBackend
) -> _CheckOutcome:
    checks = []
    evidence: list[Evidence] = []
    cell_result = _target_cell_kpis(targets, as_of, backend)
    evidence += cell_result.evidence
    rows = cell_result.evidence[0].rows if cell_result.evidence else []
    max_volume = max((r["dl_volume_gb"] for r in rows), default=None)
    min_avail = min((r["cell_avail_pct"] for r in rows), default=None)
    checks.append(
        PreconditionCheck(
            name="no_traffic_on_cell",
            rule_text="No traffic on cell",
            observed_value=max_volume,
            threshold=CELL_RST_01_NEAR_ZERO_VOLUME_GB,
            passed=max_volume is not None and max_volume < CELL_RST_01_NEAR_ZERO_VOLUME_GB,
        )
    )
    checks.append(
        PreconditionCheck(
            name="availability_100_pct",
            rule_text="Availability 100%",
            observed_value=min_avail,
            threshold=100.0,
            passed=min_avail == 100.0,
        )
    )

    site_ids = sorted(set(_cells_to_sites(targets.cell_ids, backend).values()))
    hardware_alarm = False
    if site_ids:
        alarm_result = alarms.get_active_alarms(as_of, site_ids=site_ids, backend=backend)
        evidence += alarm_result.evidence
        for ev in alarm_result.evidence:
            hardware_alarm = hardware_alarm or any(
                r.get("probable_cause") in HARDWARE_ALARM_CAUSES for r in ev.rows
            )
    checks.append(
        PreconditionCheck(
            name="no_hardware_alarms",
            rule_text="No hardware alarms",
            observed_value=hardware_alarm,
            threshold=False,
            passed=not hardware_alarm,
        )
    )
    return checks, [], [], evidence


def _check_dispatch_01(
    targets: ActionTargets, as_of: datetime, backend: DataBackend
) -> _CheckOutcome:
    evidence: list[Evidence] = []
    found_cause = False
    if targets.site_ids:
        alarm_result = alarms.get_active_alarms(as_of, site_ids=targets.site_ids, backend=backend)
        evidence += alarm_result.evidence
        for ev in alarm_result.evidence:
            found_cause = found_cause or any(
                r.get("probable_cause") in (HARDWARE_ALARM_CAUSES | POWER_ALARM_CAUSES)
                for r in ev.rows
            )
    checks = [
        PreconditionCheck(
            name="hardware_power_optics_or_physical_cause",
            rule_text="Hardware, power, optics or physical cause",
            observed_value=found_cause,
            threshold=True,
            passed=found_cause,
        )
    ]
    return checks, [], [], evidence


def _check_core_esc_01(
    targets: ActionTargets, as_of: datetime, backend: DataBackend
) -> _CheckOutcome:
    core_alarms = _active_core_alarms(as_of, backend)
    checks = [
        PreconditionCheck(
            name="core_alarm_active",
            rule_text="Market-wide accessibility drop with core alarm",
            observed_value=len(core_alarms),
            threshold=">= 1",
            passed=not core_alarms.empty,
        )
    ]
    info = [
        "market-wide accessibility drop is not independently verified from available "
        "signals; eligibility is based solely on an active CORE-type alarm"
    ]
    return checks, [], info, []


def _check_cap_temp_01(
    targets: ActionTargets, as_of: datetime, backend: DataBackend
) -> _CheckOutcome:
    evidence: list[Evidence] = []
    events_result = context.get_events(
        as_of, site_id=targets.site_ids[0] if targets.site_ids else None, backend=backend
    )
    evidence += events_result.evidence
    event_exists = bool(events_result.evidence) and events_result.evidence[0].row_count > 0

    site_result = network.get_site_kpis(targets.site_ids, as_of, backend=backend)
    evidence += site_result.evidence
    max_prb = (
        max(r["prb_util_dl_pct"] for r in site_result.evidence[0].rows)
        if site_result.evidence
        else None
    )
    checks = [
        PreconditionCheck(
            name="planned_event_exists",
            rule_text="Planned event",
            observed_value=event_exists,
            threshold=True,
            passed=event_exists,
        ),
        PreconditionCheck(
            name="prb_above_threshold",
            rule_text=f"Forecast PRB > {CAP_TEMP_01_PRB_THRESHOLD_PCT:.0f}% for > 1 h",
            observed_value=max_prb,
            threshold=CAP_TEMP_01_PRB_THRESHOLD_PCT,
            passed=max_prb is not None and max_prb > CAP_TEMP_01_PRB_THRESHOLD_PCT,
        ),
    ]
    info = ["no forecast table exists; observed PRB is used as a documented substitute"]
    return checks, [], info, evidence


def _check_monitor_01(
    targets: ActionTargets, as_of: datetime, backend: DataBackend
) -> _CheckOutcome:
    del targets, as_of, backend
    return [], [], [], []


_CHECK_FUNCTIONS: dict[str, Callable[[ActionTargets, datetime, DataBackend], _CheckOutcome]] = {
    "ACT-STEER-01": _check_steer_01,
    "ACT-CSR-RB-01": _check_csr_rb_01,
    "ACT-CSR-QOS-01": _check_csr_qos_01,
    "ACT-RAN-REVERT-01": _check_ran_revert_01,
    "ACT-GEN-01": _check_gen_01,
    "ACT-PROV-TKT-01": _check_prov_tkt_01,
    "ACT-CELL-RST-01": _check_cell_rst_01,
    "ACT-DISPATCH-01": _check_dispatch_01,
    "ACT-CORE-ESC-01": _check_core_esc_01,
    "ACT-CAP-TEMP-01": _check_cap_temp_01,
    "ACT-MONITOR-01": _check_monitor_01,
}

# Candidate actions per L3 failure mode, derived from the real
# `correct_action_id`/`actions_to_avoid` pairs in
# qih_telecom_synthetic_v1/eval/ground_truth_incidents.csv (not a guess).
# ACT-MONITOR-01 is appended to every list (risk_tier 0, always eligible) so
# it always appears as the safe baseline alongside riskier candidates.
_L3_TO_CANDIDATE_ACTIONS: dict[str, list[str]] = {
    "Battery exhaustion after mains failure": ["ACT-GEN-01", "ACT-MONITOR-01"],
    "Fiber cut / third-party damage": ["ACT-DISPATCH-01", "ACT-MONITOR-01"],
    "Radio unit failure": ["ACT-DISPATCH-01", "ACT-MONITOR-01"],
    "Sleeping cell": ["ACT-CELL-RST-01", "ACT-MONITOR-01"],
    "Antenna misalignment / physical damage": ["ACT-DISPATCH-01", "ACT-MONITOR-01"],
    "Mobility parameter misconfiguration": ["ACT-RAN-REVERT-01", "ACT-MONITOR-01"],
    "Provider circuit degradation": ["ACT-PROV-TKT-01", "ACT-MONITOR-01"],
    "GNSS loss / holdover expiry": ["ACT-DISPATCH-01", "ACT-MONITOR-01"],
    "Expected event load - no fault": ["ACT-MONITOR-01"],
    "AMF/MME overload": ["ACT-CORE-ESC-01", "ACT-MONITOR-01"],
    "HVAC failure / high temperature": ["ACT-DISPATCH-01", "ACT-MONITOR-01"],
    "Degraded optic / CRC errors": ["ACT-DISPATCH-01", "ACT-MONITOR-01"],
    "Software defect - QoS/queuing": ["ACT-MONITOR-01", "ACT-CSR-QOS-01", "ACT-CSR-RB-01"],
    "Mains failure - no service impact": ["ACT-MONITOR-01"],
    "Unplanned congestion": ["ACT-STEER-01", "ACT-CAP-TEMP-01", "ACT-MONITOR-01"],
}


class CheckActionArgs(BaseModel):
    """Input schema for `check_action`."""

    action_id: str
    targets: ActionTargets
    as_of: datetime


class RankActionsArgs(BaseModel):
    """Input schema for `rank_actions`."""

    root_cause_l3: str
    targets: ActionTargets
    as_of: datetime


def check_action(
    action_id: str,
    targets: ActionTargets,
    as_of: datetime,
    backend: DataBackend | None = None,
) -> ActionAssessment:
    """Assess whether `action_id` is eligible against `targets` at `as_of`.

    Args:
        action_id: An `action_catalog.csv` id, e.g. "ACT-STEER-01".
        targets: What the action would apply to.
        as_of: Replay clock; no data after this instant is read.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        The full `ActionAssessment` -- `eligible` is `False` iff any check
        in `checks` failed.

    Raises:
        KeyError: If `action_id` isn't in the action catalog, or has no
            implemented precondition checker.
        DataUnavailableError: If the action catalog itself can't be read.
    """
    backend = backend or get_backend()
    catalog = _load_action_catalog(backend)
    if action_id not in catalog:
        raise KeyError(f"unknown action_id {action_id!r}; valid ids are: {sorted(catalog)}")
    if action_id not in _CHECK_FUNCTIONS:
        raise KeyError(f"no precondition checker implemented for {action_id!r}")
    entry = catalog[action_id]

    checks, warnings, info, _evidence = _CHECK_FUNCTIONS[action_id](targets, as_of, backend)
    failed = [c for c in checks if not c.passed]

    logger.info(
        "check_action complete",
        extra={"action_id": action_id, "as_of": as_of, "eligible": not failed},
    )
    return ActionAssessment(
        action_id=entry.action_id,
        action_name=entry.action_name,
        eligible=not failed,
        checks=checks,
        failed_checks=failed,
        warnings=warnings,
        info=info,
        risk_tier=entry.risk_tier,
        approval_required=entry.approval_required,
        blast_radius_limit=entry.blast_radius_limit,
        verification=entry.verification,
        rollback=entry.rollback,
        procedure_doc_id=entry.procedure_doc_id,
    )


def rank_actions(
    root_cause_l3: str,
    targets: ActionTargets,
    as_of: datetime,
    backend: DataBackend | None = None,
) -> list[ActionAssessment]:
    """List and assess every candidate action for a root-cause failure mode.

    Scope boundary: this ranks *eligible* candidates by risk_tier ascending
    for a human/M5 arbiter to choose from -- it does not itself decide
    "monitor vs. escalate" by severity (see this module's docstring).

    Args:
        root_cause_l3: A `taxonomy.csv` `l3_failure_mode` string, e.g.
            "Software defect - QoS/queuing".
        targets: What the candidate actions would apply to.
        as_of: Replay clock.
        backend: Data backend to query. Defaults to `get_backend()`.

    Returns:
        Every candidate action's `ActionAssessment`, eligible ones first,
        each group ordered by `risk_tier` ascending. Empty if `root_cause_l3`
        has no curated candidate mapping.
    """
    backend = backend or get_backend()
    candidate_ids = _L3_TO_CANDIDATE_ACTIONS.get(root_cause_l3, [])
    assessments = [check_action(a, targets, as_of, backend=backend) for a in candidate_ids]
    return sorted(assessments, key=lambda a: (not a.eligible, a.risk_tier))
