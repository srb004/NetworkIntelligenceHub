"""Deterministic discriminator checklist: a scorecard per plausible root-cause family.

Where this sits in the flow:
    `InvestigationState.evidence` (every specialist's gathered `Evidence`) ->
    [this module] -> `nih.agents.nodes.hypothesis_ranker` (shown as structured
    prompt context + used to break self-consistency ties).

What it does:
    For each taxonomy L3 failure mode this module covers, runs a short,
    documented, code-only checklist against the evidence already gathered --
    e.g. "does a compare_rings item show a control-group divergence?", "do
    these CSRs share one software build?", "is there a leased circuit with a
    provider on the affected uplink?". Each check is pass/fail/unknown with
    the evidence_ids behind it; the ranker is given this scorecard as
    additional structured context, but it still writes the final narrative --
    this module never produces a Hypothesis or a verdict on the incident
    itself, only a per-candidate-cause checklist.

Key domain notes:
    - Every rule here is written from domain knowledge (the taxonomy
      descriptions, the telecom-network-analytics skill, and the existing
      `nih.tools`/`nih.config.constants` thresholds) -- never from the
      `qih_telecom_synthetic_v1/eval/` answer key, which this module (like
      every other file under `nih.agents`) never reads. See
      `backend/tests/test_agents_no_answer_key_leakage.py`.
    - Checks reason over generic fields (a tool's `verdict`, a row's
      `probable_cause`/`change_type`/`medium`, existing domain thresholds) --
      never a literal id, build string, or site name.
    - A taxonomy L3 with no registered discriminator gets an all-"unknown"
      scorecard (never a fabricated supports/contradicts).
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from typing import Any, Literal

from pydantic import BaseModel, Field

from nih.config.constants import (
    CELL_AVAIL_HEALTHY_PCT,
    HARDWARE_ALARM_CAUSES,
    HIGH_PRB_INFORMATIONAL_THRESHOLD_PCT,
    HO_SR_HEALTHY_PCT,
    KB_DISCRIMINATOR_RELEVANCE_FLOOR,
    ON_BATTERY_SPECIFIC_PROBLEMS,
    SESS_DROP_RATE_HEALTHY_PCT,
    SLEEPING_CELL_VOLUME_RATIO,
    TRAFFIC_DROP_ALARM_CAUSES,
    UL_NOISE_RISE_HEALTHY_DB,
)
from nih.tools.evidence import Evidence

Verdict = Literal["supports", "contradicts", "unknown"]


class DiscriminatorCheck(BaseModel):
    """One named, testable check for one candidate root-cause family."""

    name: str
    passed: bool | None  # None = unknown/inconclusive -- evidence not gathered this run
    detail: str
    evidence_ids: list[str] = Field(default_factory=list)


class DiscriminatorResult(BaseModel):
    """The full scorecard for one taxonomy L3 failure mode."""

    l3_failure_mode: str
    checks: list[DiscriminatorCheck]
    verdict: Verdict


# --- Shared helpers (every _check_* function below is built from these) -----


def _by_tool(evidence: dict[str, Evidence], tool_name: str) -> list[Evidence]:
    """Every `Evidence` item produced by `tool_name`, in this run."""
    return [e for e in evidence.values() if e.tool_name == tool_name]


def _rows(items: Iterable[Evidence]) -> list[tuple[dict[str, Any], str]]:
    """Flatten every (row, evidence_id) pair across a list of `Evidence` items."""
    return [(row, e.evidence_id) for e in items for row in e.rows]


def _matching(
    rows: Sequence[tuple[dict[str, Any], str]],
    predicate: Callable[[dict[str, Any]], bool],
) -> tuple[list[str], int]:
    """Evidence ids (deduped) of every row matching `predicate`, and the match count."""
    ids: list[str] = []
    count = 0
    for row, evidence_id in rows:
        if predicate(row):
            count += 1
            if evidence_id not in ids:
                ids.append(evidence_id)
    return ids, count


def _contains_any(value: Any, keywords: Sequence[str]) -> bool:
    """Whether a (possibly missing) string field contains any of `keywords`, case-insensitively."""
    if not isinstance(value, str):
        return False
    lowered = value.lower()
    return any(k in lowered for k in keywords)


def _check(
    name: str, passed: bool | None, detail: str, evidence_ids: list[str]
) -> DiscriminatorCheck:
    return DiscriminatorCheck(name=name, passed=passed, detail=detail, evidence_ids=evidence_ids)


def _pick(condition: bool, if_true: str, if_false: str) -> str:
    """A short `if/else` string picker -- keeps call sites under the line-length limit."""
    return if_true if condition else if_false


def _aggregate_verdict(checks: list[DiscriminatorCheck]) -> Verdict:
    """Majority vote over every *known* (non-`None`) check; `unknown` if none are known."""
    known = [c for c in checks if c.passed is not None]
    if not known:
        return "unknown"
    passed = sum(1 for c in known if c.passed)
    failed = len(known) - passed
    if passed > failed:
        return "supports"
    if failed > passed:
        return "contradicts"
    return "unknown"


def _result(l3: str, checks: list[DiscriminatorCheck]) -> DiscriminatorResult:
    return DiscriminatorResult(
        l3_failure_mode=l3, checks=checks, verdict=_aggregate_verdict(checks)
    )


# --- Per-L3 discriminators ---------------------------------------------------


def _check_software_defect(evidence: dict[str, Evidence]) -> DiscriminatorResult:
    l3 = "Software defect - QoS/queuing"
    compare_items = _by_tool(evidence, "compare_rings")
    control_group_ids = [e.evidence_id for e in compare_items if e.verdict == "supports"]
    c1 = _check(
        "control_group_divergence",
        (bool(compare_items) and bool(control_group_ids)) if compare_items else None,
        _pick(
            bool(control_group_ids),
            "a compare_rings item shows the affected ring diverging from a peer control",
            "no compare_rings divergence found",
        ),
        control_group_ids,
    )

    sw_rows = _rows(_by_tool(evidence, "get_sw_state") + _by_tool(evidence, "get_sw_footprint"))
    builds = {row.get("sw_build") for row, _ in sw_rows if row.get("sw_build")}
    shared_build_ids = [eid for _, eid in sw_rows]
    c2 = _check(
        "shared_software_build",
        (len(sw_rows) > 1 and len(builds) == 1) if sw_rows else None,
        _pick(
            len(builds) == 1,
            "every target node reports the same software build",
            "builds differ or unknown",
        ),
        shared_build_ids,
    )

    # `preceding_software_change`: correlate structured software-state data
    # (get_sw_state/get_sw_footprint's change_id, effective_from_local) against
    # get_recent_changes' own change_id -- not a change_type keyword guess.
    # change_type/summary are free text an operator can phrase any way; the
    # `change_id` is the one field both tools report that is guaranteed to
    # refer to the exact same real-world change.
    change_rows = _rows(_by_tool(evidence, "get_recent_changes"))
    sw_change_ids = {row.get("change_id") for row, _ in sw_rows if row.get("change_id")}
    matched_change_rows = [
        (row, eid) for row, eid in change_rows if row.get("change_id") in sw_change_ids
    ]
    matched_change_ids, change_count = _matching(matched_change_rows, lambda r: True)
    matched_sw_ids = (
        [eid for row, eid in sw_rows if row.get("change_id") in sw_change_ids]
        if change_count
        else []
    )
    c3_evidence_ids = list(dict.fromkeys(matched_change_ids + matched_sw_ids))
    c3 = _check(
        "preceding_software_change",
        (change_count > 0) if (sw_rows and change_rows) else None,
        _pick(
            bool(change_count),
            "a recorded change's change_id matches the affected nodes' current software build",
            "no recorded change's change_id matches the current software build",
        ),
        c3_evidence_ids,
    )

    # `matching_known_issue`: use the knowledge tool's own relevance ranking
    # (search_knowledge's fused BM25+embedding `score`) rather than a keyword
    # guess at what a "known issue" passage says -- a direct `get_document`
    # fetch (no score field) counts as a deliberate match on its own.
    search_rows = _rows(_by_tool(evidence, "search_knowledge"))
    doc_rows = _rows(_by_tool(evidence, "get_document"))
    search_ids, search_count = _matching(
        search_rows, lambda r: (r.get("score") or 0.0) >= KB_DISCRIMINATOR_RELEVANCE_FLOOR
    )
    doc_ids = list(dict.fromkeys(eid for _, eid in doc_rows))
    kb_ids = list(dict.fromkeys(search_ids + doc_ids))
    kb_count = search_count + len(doc_rows)
    c4 = _check(
        "matching_known_issue",
        (kb_count > 0) if (search_rows or doc_rows) else None,
        _pick(
            bool(kb_count),
            "a knowledge-vault passage scores above the relevance floor or was directly retrieved",
            "no passage scores above the relevance floor",
        ),
        kb_ids,
    )
    return _result(l3, [c1, c2, c3, c4])


def _check_degraded_optic(evidence: dict[str, Evidence]) -> DiscriminatorResult:
    l3 = "Degraded optic / CRC errors"
    transport_rows = _rows(
        _by_tool(evidence, "utilisation_history") + _by_tool(evidence, "get_csr_transport")
    )
    crc_ids, crc_count = _matching(
        transport_rows,
        lambda r: (r.get("in_crc_errors") or 0) > 0 or (r.get("out_queue_drops") or 0) > 0,
    )
    c1 = _check(
        "crc_or_queue_errors_present",
        (crc_count > 0) if transport_rows else None,
        _pick(
            bool(crc_count),
            "CRC errors/queue drops observed on the transport link",
            "none observed",
        ),
        crc_ids,
    )

    alarm_rows = _rows(_by_tool(evidence, "get_active_alarms"))
    optic_keywords = ("optic", "crc", "rx power", "signal")
    optic_ids, optic_count = _matching(
        alarm_rows,
        lambda r: (
            r.get("probable_cause") == "degradedSignal"
            or _contains_any(r.get("specific_problem"), optic_keywords)
        ),
    )
    c2 = _check(
        "optic_degradation_alarm",
        (optic_count > 0) if alarm_rows else None,
        _pick(bool(optic_count), "an alarm names optic/signal degradation", "no such alarm found"),
        optic_ids,
    )
    return _result(l3, [c1, c2])


def _check_provider_circuit(evidence: dict[str, Evidence]) -> DiscriminatorResult:
    l3 = "Provider circuit degradation"
    uplink_rows = _rows(_by_tool(evidence, "get_site_context"))
    leased_ids, leased_count = _matching(
        uplink_rows,
        lambda r: r.get("medium") == "leased_ethernet" and bool(r.get("circuit_provider")),
    )
    c1 = _check(
        "leased_circuit_present",
        (leased_count > 0) if uplink_rows else None,
        _pick(
            bool(leased_count),
            "a leased-circuit uplink with a named provider is in scope",
            "no leased uplink found",
        ),
        leased_ids,
    )

    transport_rows = _rows(
        _by_tool(evidence, "utilisation_history") + _by_tool(evidence, "get_csr_transport")
    )
    loss_ids, loss_count = _matching(transport_rows, lambda r: (r.get("loss_pct") or 0) > 0)
    utils = {round(r.get("util_out_pct", 0) or 0, -1) for r, _ in transport_rows}
    spread = loss_count > 0 and len(utils) > 1
    c2 = _check(
        "loss_independent_of_utilisation",
        spread if transport_rows else None,
        _pick(
            spread,
            "loss observed across a spread of utilisation levels, not just at peak",
            "insufficient utilisation spread to judge",
        ),
        loss_ids,
    )
    return _result(l3, [c1, c2])


def _check_fiber_cut(evidence: dict[str, Evidence]) -> DiscriminatorResult:
    l3 = "Fiber cut / third-party damage"
    alarm_rows = _rows(_by_tool(evidence, "get_active_alarms"))
    los_keywords = ("loss of signal", "link down", "los")

    def _is_los(row: dict[str, Any]) -> bool:
        return row.get("probable_cause") == "lossOfSignal" or _contains_any(
            row.get("specific_problem"), los_keywords
        )

    # Count distinct nodes by re-applying the LOS predicate per row -- not by
    # taking every row that merely shares an evidence_id with a matching row
    # (get_active_alarms groups many alarm rows, LOS and non-LOS alike, under
    # one evidence item, so the latter silently inflates the node count).
    los_ids, _ = _matching(alarm_rows, _is_los)
    distinct_nodes = {row.get("ne_id") for row, _ in alarm_rows if _is_los(row)}
    c1 = _check(
        "loss_of_signal_on_multiple_nodes",
        (len(distinct_nodes) >= 2) if alarm_rows else None,
        _pick(
            bool(distinct_nodes),
            f"loss-of-signal alarms on {len(distinct_nodes)} distinct node(s)",
            "none found",
        ),
        los_ids,
    )
    return _result(l3, [c1])


def _check_capacity_like(
    evidence: dict[str, Evidence], l3: str, require_event: bool
) -> DiscriminatorResult:
    kpi_rows = _rows(_by_tool(evidence, "get_site_kpis") + _by_tool(evidence, "get_cell_kpis"))
    high_prb_ids, high_prb_count = _matching(
        kpi_rows, lambda r: (r.get("prb_util_dl_pct") or 0) > HIGH_PRB_INFORMATIONAL_THRESHOLD_PCT
    )
    c1 = _check(
        "high_prb_utilisation",
        (high_prb_count > 0) if kpi_rows else None,
        _pick(
            bool(high_prb_count),
            "PRB utilisation above the high-load informational threshold",
            "not observed",
        ),
        high_prb_ids,
    )

    healthy_ids, unhealthy_count = _matching(
        kpi_rows, lambda r: (r.get("sess_drop_rate_pct") or 0) > SESS_DROP_RATE_HEALTHY_PCT
    )
    c2 = _check(
        "drop_rate_healthy",
        (unhealthy_count == 0) if kpi_rows else None,
        _pick(
            unhealthy_count == 0,
            "session drop rate stays within the healthy range",
            "drop rate is elevated",
        ),
        healthy_ids,
    )

    compare_items = _by_tool(evidence, "compare_rings")
    diverges = any(e.verdict == "supports" for e in compare_items)
    c3 = _check(
        "no_control_group_divergence",
        (not diverges) if compare_items else None,
        _pick(
            not diverges,
            "no ring-vs-ring divergence found (consistent with shared load, not a local fault)",
            "a control-group divergence was found -- contradicts a pure-capacity explanation",
        ),
        [e.evidence_id for e in compare_items],
    )

    checks = [c1, c2, c3]
    if require_event:
        event_items = _by_tool(evidence, "get_events")
        c4 = _check(
            "event_in_progress",
            bool(event_items) if event_items or kpi_rows else None,
            _pick(
                bool(event_items), "a venue-proximate event overlaps this window", "no event found"
            ),
            [e.evidence_id for e in event_items],
        )
        checks.append(c4)
    return _result(l3, checks)


def _check_unplanned_congestion(evidence: dict[str, Evidence]) -> DiscriminatorResult:
    return _check_capacity_like(evidence, "Unplanned congestion", require_event=False)


def _check_expected_event_load(evidence: dict[str, Evidence]) -> DiscriminatorResult:
    return _check_capacity_like(evidence, "Expected event load - no fault", require_event=True)


def _mains_check(
    evidence: dict[str, Evidence], l3: str, expect_impact: bool
) -> DiscriminatorResult:
    power_rows = _rows(_by_tool(evidence, "get_power_status"))
    alarm_ids, alarm_count = _matching(
        power_rows, lambda r: r.get("specific_problem") in ON_BATTERY_SPECIFIC_PROBLEMS
    )
    c1 = _check(
        "mains_or_battery_alarm_present",
        (alarm_count > 0) if power_rows else None,
        _pick(
            bool(alarm_count), "a mains/battery alarm is active at the site", "no such alarm found"
        ),
        alarm_ids,
    )

    kpi_rows = _rows(_by_tool(evidence, "get_site_kpis") + _by_tool(evidence, "get_cell_kpis"))
    impact_ids, impact_count = _matching(
        kpi_rows, lambda r: (r.get("sess_drop_rate_pct") or 0) > SESS_DROP_RATE_HEALTHY_PCT
    )
    impact_observed = impact_count > 0
    matches_expectation = impact_observed == expect_impact
    c2 = _check(
        "service_impact_matches_expectation",
        matches_expectation if kpi_rows else None,
        f"KPI impact {_pick(impact_observed, 'present', 'absent')}, "
        f"{_pick(matches_expectation, 'as expected', 'contradicting this cause')}",
        impact_ids,
    )
    return _result(l3, [c1, c2])


def _check_battery_exhaustion(evidence: dict[str, Evidence]) -> DiscriminatorResult:
    return _mains_check(evidence, "Battery exhaustion after mains failure", expect_impact=True)


def _check_mains_no_impact(evidence: dict[str, Evidence]) -> DiscriminatorResult:
    return _mains_check(evidence, "Mains failure - no service impact", expect_impact=False)


def _check_weather_antenna(evidence: dict[str, Evidence]) -> DiscriminatorResult:
    l3 = "Antenna misalignment / physical damage"
    weather_items = _by_tool(evidence, "get_weather_alerts")
    c1 = _check(
        "weather_alert_active",
        bool(weather_items) or None,
        _pick(
            bool(weather_items),
            "an observed weather alert is active",
            "no active weather alert found",
        ),
        [e.evidence_id for e in weather_items],
    )

    alarm_rows = _rows(_by_tool(evidence, "get_active_alarms"))
    physical_keywords = ("antenna", "ret", "vswr")
    physical_ids, physical_count = _matching(
        alarm_rows,
        lambda r: (
            r.get("probable_cause") in HARDWARE_ALARM_CAUSES
            or _contains_any(r.get("specific_problem"), physical_keywords)
        ),
    )
    c2 = _check(
        "physical_damage_alarm",
        (physical_count > 0) if alarm_rows else None,
        _pick(
            bool(physical_count),
            "an antenna/RET/VSWR-flavoured alarm is active",
            "no such alarm found",
        ),
        physical_ids,
    )
    return _result(l3, [c1, c2])


def _check_hvac(evidence: dict[str, Evidence]) -> DiscriminatorResult:
    l3 = "HVAC failure / high temperature"
    alarm_rows = _rows(_by_tool(evidence, "get_active_alarms"))
    hvac_keywords = ("hvac", "temperature", "cooling")
    hvac_ids, hvac_count = _matching(
        alarm_rows,
        lambda r: (
            r.get("probable_cause") in TRAFFIC_DROP_ALARM_CAUSES
            or _contains_any(r.get("specific_problem"), hvac_keywords)
        ),
    )
    c1 = _check(
        "hvac_or_temperature_alarm",
        (hvac_count > 0) if alarm_rows else None,
        _pick(bool(hvac_count), "an HVAC/temperature alarm is active", "no such alarm found"),
        hvac_ids,
    )
    return _result(l3, [c1])


def _check_gnss(evidence: dict[str, Evidence]) -> DiscriminatorResult:
    l3 = "GNSS loss / holdover expiry"
    alarm_rows = _rows(_by_tool(evidence, "get_active_alarms"))
    sync_keywords = ("gnss", "sync", "holdover")
    sync_ids, sync_count = _matching(
        alarm_rows, lambda r: _contains_any(r.get("specific_problem"), sync_keywords)
    )
    c1 = _check(
        "sync_or_gnss_alarm",
        (sync_count > 0) if alarm_rows else None,
        _pick(bool(sync_count), "a GNSS/sync/holdover alarm is active", "no such alarm found"),
        sync_ids,
    )

    cell_rows = _rows(_by_tool(evidence, "get_cell_kpis"))
    noise_ids, noise_count = _matching(
        cell_rows, lambda r: (r.get("ul_noise_rise_db") or 0) > UL_NOISE_RISE_HEALTHY_DB
    )
    c2 = _check(
        "ul_noise_rise_elevated",
        (noise_count > 0) if cell_rows else None,
        _pick(
            bool(noise_count),
            "UL noise rise above the healthy threshold (consistent with TDD sync loss)",
            "not observed",
        ),
        noise_ids,
    )
    return _result(l3, [c1, c2])


def _check_core(evidence: dict[str, Evidence]) -> DiscriminatorResult:
    l3 = "AMF/MME overload"
    core_items = _by_tool(evidence, "get_core_alarms")
    c1 = _check(
        "core_alarm_active",
        bool(core_items) or None,
        _pick(
            bool(core_items), "an active core-domain alarm was found", "no active core alarm found"
        ),
        [e.evidence_id for e in core_items],
    )
    return _result(l3, [c1])


def _check_sleeping_cell(evidence: dict[str, Evidence]) -> DiscriminatorResult:
    l3 = "Sleeping cell"
    cell_rows = _rows(_by_tool(evidence, "get_cell_kpis"))
    sleeping_ids, sleeping_count = _matching(
        cell_rows,
        lambda r: (
            (r.get("cell_avail_pct") == 100.0)
            and (r.get("dl_volume_gb") is not None)
            and r.get("dl_volume_gb", 0) < SLEEPING_CELL_VOLUME_RATIO * 10
        ),
    )
    c1 = _check(
        "near_zero_traffic_full_availability",
        (sleeping_count > 0) if cell_rows else None,
        _pick(
            bool(sleeping_count),
            "a cell carries near-zero traffic at 100% availability",
            "not observed",
        ),
        sleeping_ids,
    )
    return _result(l3, [c1])


def _check_radio_unit_failure(evidence: dict[str, Evidence]) -> DiscriminatorResult:
    l3 = "Radio unit failure"
    alarm_rows = _rows(_by_tool(evidence, "get_active_alarms"))
    hw_ids, hw_count = _matching(
        alarm_rows, lambda r: r.get("probable_cause") in HARDWARE_ALARM_CAUSES
    )
    c1 = _check(
        "hardware_alarm_present",
        (hw_count > 0) if alarm_rows else None,
        _pick(bool(hw_count), "a hardware-fault alarm is active", "no hardware alarm found"),
        hw_ids,
    )

    cell_rows = _rows(_by_tool(evidence, "get_cell_kpis"))
    oos_ids, oos_count = _matching(
        cell_rows, lambda r: (r.get("cell_avail_pct") or 100.0) < CELL_AVAIL_HEALTHY_PCT
    )
    c2 = _check(
        "availability_degraded",
        (oos_count > 0) if cell_rows else None,
        _pick(
            bool(oos_count),
            "cell availability is below the healthy threshold",
            "availability looks healthy",
        ),
        oos_ids,
    )
    return _result(l3, [c1, c2])


def _check_mobility_misconfig(evidence: dict[str, Evidence]) -> DiscriminatorResult:
    l3 = "Mobility parameter misconfiguration"
    change_rows = _rows(_by_tool(evidence, "get_recent_changes"))
    config_keywords = ("config", "parameter", "mobility")
    config_ids, config_count = _matching(
        change_rows, lambda r: _contains_any(r.get("change_type"), config_keywords)
    )
    c1 = _check(
        "recent_mobility_config_change",
        (config_count > 0) if change_rows else None,
        _pick(
            bool(config_count),
            "a config/parameter/mobility-type change is on record",
            "no such change found",
        ),
        config_ids,
    )

    site_rows = _rows(_by_tool(evidence, "get_site_kpis"))
    ho_ids, ho_count = _matching(
        site_rows, lambda r: (r.get("ho_sr_pct") or 100.0) < HO_SR_HEALTHY_PCT
    )
    c2 = _check(
        "handover_success_degraded",
        (ho_count > 0) if site_rows else None,
        _pick(
            bool(ho_count), "handover success rate is below the healthy threshold", "looks healthy"
        ),
        ho_ids,
    )
    return _result(l3, [c1, c2])


_DISCRIMINATOR_FUNCS: dict[str, Callable[[dict[str, Evidence]], DiscriminatorResult]] = {
    "Software defect - QoS/queuing": _check_software_defect,
    "Degraded optic / CRC errors": _check_degraded_optic,
    "Provider circuit degradation": _check_provider_circuit,
    "Fiber cut / third-party damage": _check_fiber_cut,
    "Unplanned congestion": _check_unplanned_congestion,
    "Expected event load - no fault": _check_expected_event_load,
    "Battery exhaustion after mains failure": _check_battery_exhaustion,
    "Mains failure - no service impact": _check_mains_no_impact,
    "Antenna misalignment / physical damage": _check_weather_antenna,
    "HVAC failure / high temperature": _check_hvac,
    "GNSS loss / holdover expiry": _check_gnss,
    "AMF/MME overload": _check_core,
    "Sleeping cell": _check_sleeping_cell,
    "Radio unit failure": _check_radio_unit_failure,
    "Mobility parameter misconfiguration": _check_mobility_misconfig,
}


def run_discriminators(
    evidence: dict[str, Evidence], l3_failure_modes: Sequence[str] | None = None
) -> list[DiscriminatorResult]:
    """Run every covered discriminator (or just `l3_failure_modes`, if given).

    Args:
        evidence: The run's evidence store (`InvestigationState.evidence`).
        l3_failure_modes: Restrict to these L3s, if given (e.g. the set of L3s
            the specialists' findings actually touched on). Defaults to every
            registered discriminator.

    Returns:
        One `DiscriminatorResult` per covered L3, in a stable (registration)
        order; an L3 named in `l3_failure_modes` with no registered
        discriminator is skipped (callers that need a placeholder for every
        requested L3 should check for omissions themselves).
    """
    wanted = list(l3_failure_modes) if l3_failure_modes is not None else list(_DISCRIMINATOR_FUNCS)
    return [_DISCRIMINATOR_FUNCS[l3](evidence) for l3 in wanted if l3 in _DISCRIMINATOR_FUNCS]


def discriminator_markdown(results: list[DiscriminatorResult]) -> str:
    """Render the discriminator scorecard as markdown, for the ranker's prompt context."""
    if not results:
        return "(no discriminator checks available)"
    lines = []
    for result in results:
        lines.append(f"### {result.l3_failure_mode} -- overall: {result.verdict}")
        for check in result.checks:
            status = "unknown" if check.passed is None else ("pass" if check.passed else "fail")
            lines.append(f"- [{status}] {check.name}: {check.detail}")
    return "\n".join(lines)
