"""Tests for nih.agents.discriminators: one pass-case + one fail-case per covered L3.

Builds synthetic `dict[str, Evidence]` fixtures directly (no data backend, no
LLM) -- each case checks that `run_discriminators` reaches the expected
aggregate `verdict` ("supports" for the pass case, "contradicts" for the fail
case) for the L3 under test.
"""

from __future__ import annotations

from datetime import datetime

from nih.agents.discriminators import run_discriminators
from nih.tools.evidence import Evidence, Verdict

AS_OF = datetime(2026, 10, 30, 19, 15)


def _ev(
    evidence_id: str,
    tool_name: str,
    rows: list[dict[str, object]],
    verdict: Verdict | None = None,
) -> Evidence:
    columns = list(rows[0]) if rows else []
    return Evidence(
        evidence_id=evidence_id,
        tool_name=tool_name,
        title="t",
        summary="s",
        verdict=verdict,
        rows=rows,
        row_count=len(rows),
        columns=columns,
        source_tables=[],
        as_of=AS_OF,
        generated_at=AS_OF,
    )


def _evidence_dict(*items: Evidence) -> dict[str, Evidence]:
    return {e.evidence_id: e for e in items}


def test_software_defect_pass() -> None:
    evidence = _evidence_dict(
        _ev("cr:a", "compare_rings", [{"node_id": "A"}], verdict="supports"),
        _ev("cr:b", "compare_rings", [{"node_id": "B"}], verdict="neutral"),
        _ev(
            "sw",
            "get_sw_state",
            [
                {"node_id": "A", "sw_build": "X.1", "change_id": "CHG-1"},
                {"node_id": "B", "sw_build": "X.1", "change_id": "CHG-1"},
            ],
        ),
        # change_type is deliberately NOT a "software/upgrade/firmware" keyword,
        # and the snippet is deliberately irrelevant text -- this fixture only
        # passes if preceding_software_change is change_id-driven and
        # matching_known_issue is score-driven, not keyword-driven.
        _ev("ch", "get_recent_changes", [{"change_type": "config", "change_id": "CHG-1"}]),
        _ev("kb", "search_knowledge", [{"snippet": "unrelated text", "score": 0.02}]),
    )

    [result] = run_discriminators(evidence, ["Software defect - QoS/queuing"])

    assert result.verdict == "supports"
    checks = {c.name: c for c in result.checks}
    assert checks["preceding_software_change"].passed is True
    assert checks["matching_known_issue"].passed is True


def test_software_defect_fail() -> None:
    evidence = _evidence_dict(
        _ev("cr:a", "compare_rings", [{"node_id": "A"}], verdict="neutral"),
        _ev(
            "sw",
            "get_sw_state",
            [
                {"node_id": "A", "sw_build": "X.1", "change_id": "CHG-1"},
                {"node_id": "B", "sw_build": "X.2", "change_id": "CHG-1"},
            ],
        ),
        _ev("ch", "get_recent_changes", [{"change_type": "config", "change_id": "CHG-2"}]),
        _ev("kb", "search_knowledge", [{"snippet": "unrelated", "score": 0.001}]),
    )

    [result] = run_discriminators(evidence, ["Software defect - QoS/queuing"])

    assert result.verdict == "contradicts"


def test_preceding_software_change_matches_by_change_id_not_keyword() -> None:
    """A non-software-sounding change_type still passes if its change_id matches."""
    evidence = _evidence_dict(
        _ev("sw", "get_sw_state", [{"node_id": "A", "sw_build": "X.1", "change_id": "CHG-9"}]),
        _ev(
            "ch",
            "get_recent_changes",
            [{"change_type": "maintenance window", "change_id": "CHG-9"}],
        ),
    )

    [result] = run_discriminators(evidence, ["Software defect - QoS/queuing"])

    check = next(c for c in result.checks if c.name == "preceding_software_change")
    assert check.passed is True


def test_preceding_software_change_fails_on_change_id_mismatch() -> None:
    evidence = _evidence_dict(
        _ev("sw", "get_sw_state", [{"node_id": "A", "sw_build": "X.1", "change_id": "CHG-9"}]),
        _ev(
            "ch",
            "get_recent_changes",
            [{"change_type": "software upgrade", "change_id": "CHG-OTHER"}],
        ),
    )

    [result] = run_discriminators(evidence, ["Software defect - QoS/queuing"])

    check = next(c for c in result.checks if c.name == "preceding_software_change")
    assert check.passed is False


def test_matching_known_issue_uses_relevance_score_not_keyword() -> None:
    """A high-scoring but keyword-irrelevant snippet still passes."""
    evidence = _evidence_dict(
        _ev("kb", "search_knowledge", [{"snippet": "irrelevant prose", "score": 0.03}]),
    )

    [result] = run_discriminators(evidence, ["Software defect - QoS/queuing"])

    check = next(c for c in result.checks if c.name == "matching_known_issue")
    assert check.passed is True


def test_matching_known_issue_fails_below_relevance_floor() -> None:
    evidence = _evidence_dict(
        _ev("kb", "search_knowledge", [{"snippet": "known queue/buffer issue", "score": 0.001}]),
    )

    [result] = run_discriminators(evidence, ["Software defect - QoS/queuing"])

    check = next(c for c in result.checks if c.name == "matching_known_issue")
    assert check.passed is False


def test_degraded_optic_pass() -> None:
    evidence = _evidence_dict(
        _ev("t", "utilisation_history", [{"in_crc_errors": 42, "out_queue_drops": 0}]),
        _ev(
            "a",
            "get_active_alarms",
            [{"probable_cause": "degradedSignal", "specific_problem": "Rx power low"}],
        ),
    )

    [result] = run_discriminators(evidence, ["Degraded optic / CRC errors"])

    assert result.verdict == "supports"


def test_degraded_optic_fail() -> None:
    evidence = _evidence_dict(
        _ev("t", "utilisation_history", [{"in_crc_errors": 0, "out_queue_drops": 0}]),
        _ev(
            "a",
            "get_active_alarms",
            [{"probable_cause": "powerProblem", "specific_problem": "mains"}],
        ),
    )

    [result] = run_discriminators(evidence, ["Degraded optic / CRC errors"])

    assert result.verdict == "contradicts"


def test_provider_circuit_pass() -> None:
    evidence = _evidence_dict(
        _ev("ctx", "get_site_context", [{"medium": "leased_ethernet", "circuit_provider": "Acme"}]),
        _ev(
            "t",
            "get_csr_transport",
            [{"util_out_pct": 20.0, "loss_pct": 1.0}, {"util_out_pct": 80.0, "loss_pct": 2.0}],
        ),
    )

    [result] = run_discriminators(evidence, ["Provider circuit degradation"])

    assert result.verdict == "supports"


def test_provider_circuit_fail() -> None:
    evidence = _evidence_dict(
        _ev("ctx", "get_site_context", [{"medium": "fiber", "circuit_provider": None}]),
        _ev("t", "get_csr_transport", [{"util_out_pct": 50.0, "loss_pct": 0.0}]),
    )

    [result] = run_discriminators(evidence, ["Provider circuit degradation"])

    assert result.verdict == "contradicts"


def test_fiber_cut_pass() -> None:
    evidence = _evidence_dict(
        _ev(
            "a",
            "get_active_alarms",
            [
                {"ne_id": "NODE-A", "probable_cause": "lossOfSignal", "specific_problem": "LOS"},
                {"ne_id": "NODE-B", "probable_cause": "lossOfSignal", "specific_problem": "LOS"},
            ],
        )
    )

    [result] = run_discriminators(evidence, ["Fiber cut / third-party damage"])

    assert result.verdict == "supports"


def test_fiber_cut_fail() -> None:
    evidence = _evidence_dict(
        _ev("a", "get_active_alarms", [{"ne_id": "NODE-A", "probable_cause": "powerProblem"}])
    )

    [result] = run_discriminators(evidence, ["Fiber cut / third-party damage"])

    assert result.verdict == "contradicts"


def test_fiber_cut_counts_only_los_rows_not_whole_evidence_item() -> None:
    """Regression: one evidence item mixing LOS and non-LOS rows must not
    inflate the distinct-node count with the non-LOS row's node."""
    evidence = _evidence_dict(
        _ev(
            "a",
            "get_active_alarms",
            [
                {"ne_id": "NODE-A", "probable_cause": "lossOfSignal", "specific_problem": "LOS"},
                {"ne_id": "NODE-B", "probable_cause": "lossOfSignal", "specific_problem": "LOS"},
                {"ne_id": "NODE-C", "probable_cause": "powerProblem", "specific_problem": "mains"},
            ],
        )
    )

    [result] = run_discriminators(evidence, ["Fiber cut / third-party damage"])

    check = result.checks[0]
    assert check.name == "loss_of_signal_on_multiple_nodes"
    assert "2 distinct node(s)" in check.detail


def test_unplanned_congestion_pass() -> None:
    evidence = _evidence_dict(
        _ev("k", "get_site_kpis", [{"prb_util_dl_pct": 96.0, "sess_drop_rate_pct": 0.2}]),
        _ev("cr", "compare_rings", [{"node_id": "A"}], verdict="neutral"),
    )

    [result] = run_discriminators(evidence, ["Unplanned congestion"])

    assert result.verdict == "supports"


def test_unplanned_congestion_fail() -> None:
    evidence = _evidence_dict(
        _ev("k", "get_site_kpis", [{"prb_util_dl_pct": 50.0, "sess_drop_rate_pct": 5.0}]),
        _ev("cr", "compare_rings", [{"node_id": "A"}], verdict="supports"),
    )

    [result] = run_discriminators(evidence, ["Unplanned congestion"])

    assert result.verdict == "contradicts"


def test_expected_event_load_pass() -> None:
    evidence = _evidence_dict(
        _ev("k", "get_site_kpis", [{"prb_util_dl_pct": 96.0, "sess_drop_rate_pct": 0.2}]),
        _ev("cr", "compare_rings", [{"node_id": "A"}], verdict="neutral"),
        _ev("ev", "get_events", [{"event_name": "x"}]),
    )

    [result] = run_discriminators(evidence, ["Expected event load - no fault"])

    assert result.verdict == "supports"


def test_expected_event_load_fail() -> None:
    evidence = _evidence_dict(
        _ev("k", "get_site_kpis", [{"prb_util_dl_pct": 50.0, "sess_drop_rate_pct": 5.0}]),
        _ev("cr", "compare_rings", [{"node_id": "A"}], verdict="supports"),
    )

    [result] = run_discriminators(evidence, ["Expected event load - no fault"])

    assert result.verdict == "contradicts"


def test_battery_exhaustion_pass() -> None:
    evidence = _evidence_dict(
        _ev("p", "get_power_status", [{"specific_problem": "Mains failure"}]),
        _ev("k", "get_site_kpis", [{"sess_drop_rate_pct": 10.0}]),
    )

    [result] = run_discriminators(evidence, ["Battery exhaustion after mains failure"])

    assert result.verdict == "supports"


def test_battery_exhaustion_fail() -> None:
    evidence = _evidence_dict(
        _ev("p", "get_power_status", [{"specific_problem": None}]),
        _ev("k", "get_site_kpis", [{"sess_drop_rate_pct": 0.1}]),
    )

    [result] = run_discriminators(evidence, ["Battery exhaustion after mains failure"])

    assert result.verdict == "contradicts"


def test_mains_no_impact_pass() -> None:
    evidence = _evidence_dict(
        _ev("p", "get_power_status", [{"specific_problem": "Mains failure"}]),
        _ev("k", "get_site_kpis", [{"sess_drop_rate_pct": 0.1}]),
    )

    [result] = run_discriminators(evidence, ["Mains failure - no service impact"])

    assert result.verdict == "supports"


def test_mains_no_impact_fail() -> None:
    evidence = _evidence_dict(
        _ev("p", "get_power_status", [{"specific_problem": None}]),
        _ev("k", "get_site_kpis", [{"sess_drop_rate_pct": 10.0}]),
    )

    [result] = run_discriminators(evidence, ["Mains failure - no service impact"])

    assert result.verdict == "contradicts"


def test_weather_antenna_pass() -> None:
    evidence = _evidence_dict(
        _ev("w", "get_weather_alerts", [{"active_alert": "storm"}]),
        _ev(
            "a",
            "get_active_alarms",
            [{"probable_cause": "fanFailure", "specific_problem": "antenna misalignment"}],
        ),
    )

    [result] = run_discriminators(evidence, ["Antenna misalignment / physical damage"])

    assert result.verdict == "supports"


def test_weather_antenna_fail() -> None:
    evidence = _evidence_dict(
        _ev(
            "a",
            "get_active_alarms",
            [{"probable_cause": "powerProblem", "specific_problem": "mains"}],
        )
    )

    [result] = run_discriminators(evidence, ["Antenna misalignment / physical damage"])

    assert result.verdict == "contradicts"


def test_hvac_pass() -> None:
    evidence = _evidence_dict(
        _ev(
            "a",
            "get_active_alarms",
            [
                {
                    "probable_cause": "heatingVentCoolingSystemProblem",
                    "specific_problem": "HVAC fault",
                }
            ],
        )
    )

    [result] = run_discriminators(evidence, ["HVAC failure / high temperature"])

    assert result.verdict == "supports"


def test_hvac_fail() -> None:
    evidence = _evidence_dict(
        _ev(
            "a",
            "get_active_alarms",
            [{"probable_cause": "powerProblem", "specific_problem": "mains"}],
        )
    )

    [result] = run_discriminators(evidence, ["HVAC failure / high temperature"])

    assert result.verdict == "contradicts"


def test_gnss_pass() -> None:
    evidence = _evidence_dict(
        _ev("a", "get_active_alarms", [{"specific_problem": "GNSS holdover expired"}]),
        _ev("c", "get_cell_kpis", [{"ul_noise_rise_db": 12.0}]),
    )

    [result] = run_discriminators(evidence, ["GNSS loss / holdover expiry"])

    assert result.verdict == "supports"


def test_gnss_fail() -> None:
    evidence = _evidence_dict(
        _ev("a", "get_active_alarms", [{"specific_problem": "mains"}]),
        _ev("c", "get_cell_kpis", [{"ul_noise_rise_db": 1.0}]),
    )

    [result] = run_discriminators(evidence, ["GNSS loss / holdover expiry"])

    assert result.verdict == "contradicts"


def test_core_amf_pass() -> None:
    evidence = _evidence_dict(_ev("c", "get_core_alarms", [{"ne_id": "AMF-1"}]))

    [result] = run_discriminators(evidence, ["AMF/MME overload"])

    assert result.verdict == "supports"


def test_core_amf_fail() -> None:
    evidence: dict[str, Evidence] = {}

    [result] = run_discriminators(evidence, ["AMF/MME overload"])

    assert result.verdict == "unknown"


def test_sleeping_cell_pass() -> None:
    evidence = _evidence_dict(
        _ev("c", "get_cell_kpis", [{"cell_avail_pct": 100.0, "dl_volume_gb": 0.01}])
    )

    [result] = run_discriminators(evidence, ["Sleeping cell"])

    assert result.verdict == "supports"


def test_sleeping_cell_fail() -> None:
    evidence = _evidence_dict(
        _ev("c", "get_cell_kpis", [{"cell_avail_pct": 100.0, "dl_volume_gb": 5.0}])
    )

    [result] = run_discriminators(evidence, ["Sleeping cell"])

    assert result.verdict == "contradicts"


def test_radio_unit_failure_pass() -> None:
    evidence = _evidence_dict(
        _ev("a", "get_active_alarms", [{"probable_cause": "transmitterFailure"}]),
        _ev("c", "get_cell_kpis", [{"cell_avail_pct": 10.0}]),
    )

    [result] = run_discriminators(evidence, ["Radio unit failure"])

    assert result.verdict == "supports"


def test_radio_unit_failure_fail() -> None:
    evidence = _evidence_dict(
        _ev("a", "get_active_alarms", [{"probable_cause": "powerProblem"}]),
        _ev("c", "get_cell_kpis", [{"cell_avail_pct": 100.0}]),
    )

    [result] = run_discriminators(evidence, ["Radio unit failure"])

    assert result.verdict == "contradicts"


def test_mobility_misconfig_pass() -> None:
    evidence = _evidence_dict(
        _ev("ch", "get_recent_changes", [{"change_type": "mobility parameter change"}]),
        _ev("k", "get_site_kpis", [{"ho_sr_pct": 80.0}]),
    )

    [result] = run_discriminators(evidence, ["Mobility parameter misconfiguration"])

    assert result.verdict == "supports"


def test_mobility_misconfig_fail() -> None:
    evidence = _evidence_dict(
        _ev("ch", "get_recent_changes", [{"change_type": "software"}]),
        _ev("k", "get_site_kpis", [{"ho_sr_pct": 99.9}]),
    )

    [result] = run_discriminators(evidence, ["Mobility parameter misconfiguration"])

    assert result.verdict == "contradicts"


def test_unregistered_l3_is_skipped_not_fabricated() -> None:
    results = run_discriminators({}, ["No trouble found"])

    assert results == []


def test_run_discriminators_with_no_restriction_covers_every_registered_l3() -> None:
    results = run_discriminators({})

    l3s = {r.l3_failure_mode for r in results}
    assert "Software defect - QoS/queuing" in l3s
    assert len(results) == len(l3s)
    assert all(r.verdict == "unknown" for r in results)
