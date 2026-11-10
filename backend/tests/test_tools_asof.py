"""Tests for nih.tools.asof -- one test per as_of leakage rule.

Where this sits in the flow:
    This is the safety-critical module the whole M3-A milestone exists to
    get right: every rule in docs/05_data_plan.md's leakage table, verified
    in isolation (SQL-fragment params + pandas masking), independent of any
    particular domain tool.

What it does:
    Builds tiny pandas DataFrames shaped like each table family, runs the
    relevant `asof.*` filter/mask function, and checks the exact visibility/
    masking behaviour the milestone brief specifies.
"""

from __future__ import annotations

from datetime import date, datetime

import pandas as pd
import pytest

from nih.tools import asof

# --- Cell PM: hidden until file arrival ---------------------------------------


def test_cell_pm_hidden_until_file_arrival() -> None:
    """A row with `ts_local <= as_of` is still invisible if its file hasn't arrived."""
    as_of = datetime(2026, 10, 30, 19, 0)
    filt = asof.cell_pm_filter(as_of)

    assert filt.params == {"as_of": as_of}
    # The fragment must gate on both ts_local and file_received_ts_local.
    assert "ts_local <= :as_of" in filt.where_sql
    assert "file_received_ts_local <= :as_of" in filt.where_sql


def test_cell_pm_visible_once_file_has_arrived(tmp_duckdb_frame) -> None:
    """End-to-end: a late file becomes visible exactly once it has arrived."""
    df = pd.DataFrame(
        [
            {
                "ts_local": datetime(2026, 10, 30, 18, 0),
                "file_received_ts_local": datetime(2026, 10, 30, 19, 30),
            }
        ]
    )
    filt = asof.cell_pm_filter(datetime(2026, 10, 30, 19, 0))
    visible_early = tmp_duckdb_frame(df, filt)
    assert visible_early.empty

    filt_later = asof.cell_pm_filter(datetime(2026, 10, 30, 19, 31))
    visible_later = tmp_duckdb_frame(df, filt_later)
    assert len(visible_later) == 1


# --- Transport PM: no arrival concept ------------------------------------------


def test_transport_pm_has_no_arrival_concept(tmp_duckdb_frame) -> None:
    """Transport PM is visible on `ts_local` alone -- no arrival-delay column."""
    df = pd.DataFrame([{"ts_local": datetime(2026, 10, 30, 19, 0)}])

    filt = asof.transport_pm_filter(datetime(2026, 10, 30, 19, 0))
    assert "file_received" not in filt.where_sql
    assert len(tmp_duckdb_frame(df, filt)) == 1

    filt_before = asof.transport_pm_filter(datetime(2026, 10, 30, 18, 59))
    assert tmp_duckdb_frame(df, filt_before).empty


# --- Alarms: active + cleared-time masking -------------------------------------


def test_alarm_cleared_later_still_shows_active_but_hides_clear_time() -> None:
    """An alarm that clears after as_of still counts as active; its clear time is hidden."""
    as_of_utc = datetime(2026, 10, 30, 23, 15)
    df = pd.DataFrame(
        [
            {
                "event_time_utc": datetime(2026, 10, 30, 22, 0),
                "received_time_utc": datetime(2026, 10, 30, 22, 5),
                "cleared_time_utc": datetime(2026, 10, 31, 1, 0),
                "cleared_time_local": datetime(2026, 10, 30, 21, 0),
            }
        ]
    )

    masked = asof.mask_alarm_cleared_time(df, as_of_utc)

    assert pd.isna(masked.loc[0, "cleared_time_utc"])
    assert pd.isna(masked.loc[0, "cleared_time_local"])


def test_alarm_cleared_before_as_of_keeps_its_clear_time() -> None:
    """An alarm already cleared before as_of keeps its real clear time."""
    as_of_utc = datetime(2026, 10, 30, 23, 15)
    cleared = datetime(2026, 10, 30, 20, 0)
    df = pd.DataFrame([{"cleared_time_utc": cleared, "cleared_time_local": cleared}])

    masked = asof.mask_alarm_cleared_time(df, as_of_utc)

    assert masked.loc[0, "cleared_time_utc"] == cleared


def test_alarm_not_yet_received_is_invisible(tmp_duckdb_frame) -> None:
    """`alarms_filter` excludes a row whose `received_time_utc` is after as_of."""
    df = pd.DataFrame([{"received_time_utc": datetime(2026, 10, 30, 23, 30)}])
    filt = asof.alarms_filter(datetime(2026, 10, 30, 23, 15))

    assert tmp_duckdb_frame(df, filt).empty


# --- Tickets: masked status, resolution fields, parent link --------------------


def test_ticket_future_resolution_masked_to_open() -> None:
    """A ticket resolved/closed after as_of shows status 'Open' with fields nulled."""
    as_of = datetime(2026, 10, 30, 19, 0)
    df = pd.DataFrame(
        [
            {
                "status": "Resolved",
                "resolution_code": "Software defect",
                "resolved_ts_local": datetime(2026, 10, 30, 19, 30),
                "resolved_ts_utc": datetime(2026, 10, 30, 23, 30),
                "closed_ts_local": datetime(2026, 10, 31, 12, 0),
                "closed_ts_utc": datetime(2026, 10, 31, 16, 0),
                "parent_ticket_id": "TT-1",
            }
        ]
    )

    masked = asof.mask_ticket_future_fields(df, as_of)

    row = masked.iloc[0]
    assert row["status"] == "Open"
    assert pd.isna(row["resolution_code"])
    assert pd.isna(row["resolved_ts_local"])
    assert pd.isna(row["closed_ts_local"])
    assert pd.isna(row["parent_ticket_id"])


def test_ticket_already_resolved_before_as_of_shows_real_status() -> None:
    """A ticket resolved/closed before as_of keeps its real status and fields."""
    as_of = datetime(2026, 10, 31, 13, 0)
    df = pd.DataFrame(
        [
            {
                "status": "Closed",
                "resolution_code": "Software defect",
                "resolved_ts_local": datetime(2026, 10, 31, 3, 10),
                "resolved_ts_utc": datetime(2026, 10, 31, 7, 10),
                "closed_ts_local": datetime(2026, 10, 31, 12, 0),
                "closed_ts_utc": datetime(2026, 10, 31, 16, 0),
                "parent_ticket_id": None,
            }
        ]
    )

    masked = asof.mask_ticket_future_fields(df, as_of)

    assert masked.iloc[0]["status"] == "Closed"
    assert masked.iloc[0]["resolution_code"] == "Software defect"


_PRIMARY_SCENARIO_NOTES = (
    "19:44 MKC044 on battery - tracking separately.\n"
    "20:15 RF opt on bridge, recommends steering.\n"
    "23:30 load easing post-event. Leaving open for RCA.\n"
    "Oct 31 00:40 vendor TAC: symptoms match KI-7712, CSR-OS 7.5.0.\n"
    "Oct 31 03:10 rollback complete on 12 CSRs."
)


def test_work_notes_trimmed_to_as_of_reconstructed_timestamp() -> None:
    """Lines are kept only up to as_of, reconstructing real dates across midnight."""
    created = datetime(2026, 10, 30, 18, 0)
    as_of = datetime(2026, 10, 30, 19, 15)

    trimmed = asof.trim_work_notes(
        _PRIMARY_SCENARIO_NOTES, created, as_of, closed_before_as_of=False
    )

    assert trimmed == ""
    assert "KI-7712" not in (trimmed or "")


def test_work_notes_include_same_day_lines_up_to_as_of() -> None:
    """A later as_of on the same day includes the lines logged by then."""
    created = datetime(2026, 10, 30, 18, 0)
    as_of = datetime(2026, 10, 30, 20, 30)

    trimmed = asof.trim_work_notes(
        _PRIMARY_SCENARIO_NOTES, created, as_of, closed_before_as_of=False
    )

    assert "19:44" in (trimmed or "")
    assert "20:15" in (trimmed or "")
    assert "23:30" not in (trimmed or "")
    assert "KI-7712" not in (trimmed or "")


def test_work_notes_kept_fully_when_closed_before_as_of() -> None:
    """A ticket already closed before as_of returns its notes whole, unfiltered."""
    created = datetime(2026, 10, 30, 18, 0)
    as_of = datetime(2026, 10, 31, 13, 0)

    trimmed = asof.trim_work_notes(
        _PRIMARY_SCENARIO_NOTES, created, as_of, closed_before_as_of=True
    )

    assert trimmed == _PRIMARY_SCENARIO_NOTES


def test_work_notes_visible_after_rollback_at_later_as_of() -> None:
    """At as_of after the rollback, the KI-7712 note is legitimately visible."""
    created = datetime(2026, 10, 30, 18, 0)
    as_of = datetime(2026, 10, 31, 4, 0)

    trimmed = asof.trim_work_notes(
        _PRIMARY_SCENARIO_NOTES, created, as_of, closed_before_as_of=False
    )

    assert "KI-7712" in (trimmed or "")


def test_is_ticket_closed_before_treats_missing_value_as_not_closed() -> None:
    """A null/NaT closed_ts_local is "not closed", not an error."""
    as_of = datetime(2026, 10, 30, 19, 0)
    assert asof.is_ticket_closed_before(None, as_of) is False
    assert asof.is_ticket_closed_before(pd.NaT, as_of) is False


# --- Changes: planned-vs-actual visibility, actual_end/status masking ---------


def test_change_visible_as_planned_before_actual_start() -> None:
    """A change not yet started is visible once its planned_start passes, as 'Planned'."""
    as_of = datetime(2026, 10, 30, 18, 0)
    df = pd.DataFrame(
        [
            {
                "actual_start_local": None,
                "planned_start_local": datetime(2026, 10, 30, 17, 0),
                "actual_end_local": None,
                "actual_end_utc": None,
                "status": "Scheduled",
            }
        ]
    )

    masked = asof.mask_change_future_fields(df, as_of)

    assert masked.iloc[0]["status"] == "Planned"
    assert pd.isna(masked.iloc[0]["actual_end_local"])


def test_change_excluded_when_planned_start_after_as_of(tmp_duckdb_frame) -> None:
    """A change whose planned_start is still in the future is excluded entirely."""
    df = pd.DataFrame(
        [
            {
                "actual_start_local": None,
                "planned_start_local": datetime(2026, 10, 30, 21, 20),
            }
        ]
    )
    filt = asof.changes_filter(datetime(2026, 10, 30, 19, 15))

    assert tmp_duckdb_frame(df, filt).empty


def test_change_actual_end_masked_when_in_future() -> None:
    """A started change whose actual_end is after as_of has its end/status masked."""
    as_of = datetime(2026, 10, 30, 19, 0)
    df = pd.DataFrame(
        [
            {
                "actual_start_local": datetime(2026, 10, 30, 18, 0),
                "planned_start_local": datetime(2026, 10, 30, 18, 0),
                "actual_end_local": datetime(2026, 10, 30, 20, 0),
                "actual_end_utc": datetime(2026, 10, 31, 0, 0),
                "status": "Completed",
            }
        ]
    )

    masked = asof.mask_change_future_fields(df, as_of)

    assert masked.iloc[0]["status"] == "In Progress"
    assert pd.isna(masked.iloc[0]["actual_end_local"])


# --- Software state: flips in both directions ----------------------------------


def test_sw_state_flips_forward_and_rollback_both_directions(tmp_duckdb_frame) -> None:
    """A rollout is visible once effective_from passes; a later rollback flips it back."""
    df = pd.DataFrame(
        [
            {
                "sw_build": "7.4.2",
                "effective_from_local": datetime(2026, 1, 1),
                "effective_to_local": datetime(2026, 10, 27, 2, 0),
            },
            {
                "sw_build": "7.5.0",
                "effective_from_local": datetime(2026, 10, 27, 2, 0),
                "effective_to_local": datetime(2026, 10, 31, 3, 0),
            },
            {
                "sw_build": "7.4.2",
                "effective_from_local": datetime(2026, 10, 31, 3, 0),
                "effective_to_local": None,
            },
        ]
    )

    at_primary_scenario = tmp_duckdb_frame(
        df, asof.sw_history_filter(datetime(2026, 10, 30, 19, 15))
    )
    assert at_primary_scenario["sw_build"].tolist() == ["7.5.0"]

    after_rollback = tmp_duckdb_frame(df, asof.sw_history_filter(datetime(2026, 10, 31, 4, 0)))
    assert after_rollback["sw_build"].tolist() == ["7.4.2"]


def test_sw_state_hidden_before_effective_from(tmp_duckdb_frame) -> None:
    """A build is invisible before its own effective_from."""
    df = pd.DataFrame(
        [
            {
                "sw_build": "7.5.0",
                "effective_from_local": datetime(2026, 10, 27, 2, 0),
                "effective_to_local": None,
            }
        ]
    )
    filt = asof.sw_history_filter(datetime(2026, 10, 27, 1, 0))

    assert tmp_duckdb_frame(df, filt).empty


# --- Dispatches: future sub-fields masked --------------------------------------


def test_dispatch_future_subfields_masked() -> None:
    """Arrival/completion sub-fields are nulled individually once they're in the future."""
    as_of = datetime(2026, 10, 30, 19, 0)
    df = pd.DataFrame(
        [
            {
                "dispatched_ts_local": datetime(2026, 10, 30, 18, 0),
                "arrived_ts_local": datetime(2026, 10, 30, 18, 30),
                "arrived_ts_utc": datetime(2026, 10, 30, 22, 30),
                "completed_ts_local": datetime(2026, 10, 30, 20, 0),
                "completed_ts_utc": datetime(2026, 10, 31, 0, 0),
                "outcome": "Replaced optic",
                "parts_replaced": "SFP module",
                "tech_notes": "done",
            }
        ]
    )

    masked = asof.mask_dispatch_future_fields(df, as_of)

    row = masked.iloc[0]
    assert row["arrived_ts_local"] == datetime(2026, 10, 30, 18, 30)
    assert pd.isna(row["completed_ts_local"])
    assert pd.isna(row["outcome"])
    assert pd.isna(row["parts_replaced"])
    assert pd.isna(row["tech_notes"])


# --- Weather: observed-only, as_of-gated ---------------------------------------


def test_weather_observed_requires_as_of(tmp_duckdb_frame) -> None:
    """Observed weather is invisible until its own ts_local passes."""
    df = pd.DataFrame([{"ts_local": datetime(2026, 10, 30, 20, 0)}])
    filt = asof.weather_observed_filter(datetime(2026, 10, 30, 19, 0))

    assert tmp_duckdb_frame(df, filt).empty


# --- as_of_to_utc / default_window ---------------------------------------------


def test_as_of_to_utc_shifts_four_hours_forward() -> None:
    """local = utc - 4h, so utc = local + 4h."""
    local = datetime(2026, 10, 30, 19, 15)
    assert asof.as_of_to_utc(local) == datetime(2026, 10, 30, 23, 15)


def test_default_window_ends_exactly_at_as_of() -> None:
    """The default window always ends at as_of, starting `hours` earlier."""
    as_of = datetime(2026, 10, 30, 19, 15)
    window = asof.default_window(as_of, 2.0)

    assert window.end == as_of
    assert window.start == datetime(2026, 10, 30, 17, 15)


def test_event_time_filter_rejects_non_allowlisted_column() -> None:
    """A column outside the allowlist raises, rather than silently building unsafe SQL."""
    with pytest.raises(ValueError, match="not allowlisted"):
        asof.event_time_filter("some_other_column", datetime(2026, 10, 30, 19, 15))


# --- Knowledge vault (M4): date-granularity doc_date visibility ---------------


def test_kb_doc_visible_at_the_primary_scenario_as_of() -> None:
    """KV-001 (doc_date 2026-10-19) is visible at the primary scenario as_of (30 Oct 19:15)."""
    assert asof.kb_doc_visible(date(2026, 10, 19), datetime(2026, 10, 30, 19, 15))


def test_kb_doc_not_visible_before_its_publication_date() -> None:
    """KV-001 (doc_date 2026-10-19) must not be visible at any time on 18 Oct."""
    assert not asof.kb_doc_visible(date(2026, 10, 19), datetime(2026, 10, 18, 23, 59))


def test_kb_doc_visible_on_its_own_publication_date() -> None:
    """A doc is visible at any time on its own doc_date (date granularity, no time-of-day)."""
    assert asof.kb_doc_visible(date(2026, 10, 19), datetime(2026, 10, 19, 0, 0))
