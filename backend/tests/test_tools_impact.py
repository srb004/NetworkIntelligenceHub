"""Tests for nih.tools.impact (fixture-driven, DuckDB in-memory).

Where this sits in the flow:
    End-to-end tool-level test for the primary scenario's central safety check:
    `get_tickets` must mask future resolution and trim work notes so the
    KI-7712 line never leaks before it actually happened. Also covers
    `get_care_contacts`/`get_dispatches`.
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd
import pytest

from nih.data.duckdb_backend import DuckDBBackend
from nih.tools.impact import get_care_contacts, get_dispatches, get_tickets, list_incident_history

_PRIMARY_SCENARIO_NOTES = (
    "19:44 MKC044 on battery - tracking separately.\n"
    "23:30 load easing post-event. Leaving open for RCA.\n"
    "Oct 31 00:40 vendor TAC: symptoms match KI-7712, CSR-OS 7.5.0.\n"
    "Oct 31 03:10 rollback complete on 12 CSRs."
)


def _ticket_row(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "ticket_id": "TT-2600063",
        "created_ts_local": datetime(2026, 10, 30, 19, 10),
        "source": "NOC",
        "priority": "P2",
        "status": "Resolved",
        "title": "Session drops near venue",
        "description": "Drops rising around the arena",
        "category_reported": "Capacity",
        "work_notes": _PRIMARY_SCENARIO_NOTES,
        "site_id": "MKC021",
        "ne_id": None,
        "assigned_group": "noc-tier2",
        "created_by": "noc.t2.05",
        "parent_ticket_id": None,
        "related_change_id": "CHG-1030-E01",
        "resolution_code": "Software defect - CSR rolled back",
        "resolved_ts_local": datetime(2026, 10, 31, 3, 10),
        "closed_ts_local": datetime(2026, 10, 31, 12, 0),
        "ring_id": "R3",
    }
    base.update(overrides)
    return base


def test_get_tickets_masks_status_and_trims_notes_at_primary_scenario_as_of() -> None:
    """No visible field of the ticket may contain the KI-7712 match at the primary
    scenario as_of."""
    backend = DuckDBBackend.from_dataframes({"fact_tickets": pd.DataFrame([_ticket_row()])})

    result = get_tickets(datetime(2026, 10, 30, 19, 15), site_ids=["MKC021"], backend=backend)

    row = result.evidence[0].rows[0]
    assert row["status"] == "Open"
    assert row["resolution_code"] is None
    assert row["resolved_ts_local"] is None
    assert row["closed_ts_local"] is None
    assert "KI-7712" not in (row["work_notes"] or "")
    assert "KI-7712" not in (row["title"] or "")
    assert "KI-7712" not in (row["description"] or "")


def test_get_tickets_reveals_full_text_after_rollback() -> None:
    """At a later as_of (after the rollback), the real status and notes are visible."""
    backend = DuckDBBackend.from_dataframes({"fact_tickets": pd.DataFrame([_ticket_row()])})

    result = get_tickets(datetime(2026, 10, 31, 13, 0), site_ids=["MKC021"], backend=backend)

    row = result.evidence[0].rows[0]
    assert row["status"] == "Resolved"
    assert "KI-7712" in row["work_notes"]


def test_get_tickets_requires_exactly_one_scope() -> None:
    """Passing both or neither of site_ids/ring_id is a caller error."""
    backend = DuckDBBackend.from_dataframes({"fact_tickets": pd.DataFrame([_ticket_row()])})

    with pytest.raises(ValueError, match="exactly one"):
        get_tickets(datetime(2026, 10, 30, 19, 15), backend=backend)


def test_get_care_contacts_counts_by_category() -> None:
    """Care contacts are counted by (serving_site_id, category)."""
    contacts = pd.DataFrame(
        [
            {
                "serving_site_id": "MKC021",
                "contact_ts_local": datetime(2026, 10, 30, 19, 0),
                "category": "Slow data",
                "ring_id": "R3",
            },
            {
                "serving_site_id": "MKC021",
                "contact_ts_local": datetime(2026, 10, 30, 19, 5),
                "category": "Slow data",
                "ring_id": "R3",
            },
        ]
    )
    backend = DuckDBBackend.from_dataframes({"fact_care_contacts": contacts})

    result = get_care_contacts(datetime(2026, 10, 30, 19, 15), site_ids=["MKC021"], backend=backend)

    assert result.evidence[0].rows[0]["contact_count"] == 2


def test_list_incident_history_groups_duplicates_and_takes_worst_severity() -> None:
    """A root ticket plus its duplicate fold into one incident, severity = worst of the group.

    `parent_ticket_id` is itself a `_TICKET_MASKED_FIELDS` entry -- a
    duplicate is only linked to its root once *that ticket* resolves, so
    both tickets here must resolve/close before this test's `as_of` for the
    link to be visible (the realistic, as_of-safe case this test covers).
    """
    root = _ticket_row(
        ticket_id="TT-2600063",
        created_ts_local=datetime(2026, 10, 30, 19, 4),
        priority="P2",
        site_id="MKC021",
        title="Multiple cell QoS threshold alarms",
        parent_ticket_id=None,
        resolved_ts_local=datetime(2026, 10, 30, 19, 20),
        closed_ts_local=datetime(2026, 10, 30, 19, 25),
    )
    duplicate = _ticket_row(
        ticket_id="TT-2600065",
        created_ts_local=datetime(2026, 10, 30, 19, 38),
        priority="P1",
        site_id="MKC027",
        title="Concert-goers: slow data",
        parent_ticket_id="TT-2600063",
        resolved_ts_local=datetime(2026, 10, 30, 19, 45),
        closed_ts_local=datetime(2026, 10, 30, 19, 50),
    )
    backend = DuckDBBackend.from_dataframes({"fact_tickets": pd.DataFrame([root, duplicate])})

    result = list_incident_history(
        datetime(2026, 10, 30, 0, 0),
        datetime(2026, 10, 31, 0, 0),
        datetime(2026, 10, 30, 23, 0),
        backend=backend,
    )

    rows = result.evidence[0].rows
    assert len(rows) == 1
    incident = rows[0]
    assert incident["incident_id"] == "TT-2600063"
    assert incident["ticket_count"] == 2
    assert incident["severity"] == "critical"  # worst of P2/P1 is P1
    assert incident["site_ids"] == ["MKC021", "MKC027"]
    assert incident["first_seen"] == datetime(2026, 10, 30, 19, 4)


def test_list_incident_history_clips_window_to_as_of() -> None:
    """A ticket created after as_of is never returned, even if `end` is later."""
    visible = _ticket_row(
        ticket_id="TT-1", created_ts_local=datetime(2026, 10, 30, 10, 0), parent_ticket_id=None
    )
    future = _ticket_row(
        ticket_id="TT-2", created_ts_local=datetime(2026, 10, 30, 20, 0), parent_ticket_id=None
    )
    backend = DuckDBBackend.from_dataframes({"fact_tickets": pd.DataFrame([visible, future])})

    result = list_incident_history(
        datetime(2026, 10, 30, 0, 0),
        datetime(2026, 10, 31, 0, 0),
        datetime(2026, 10, 30, 19, 15),
        backend=backend,
    )

    incident_ids = {row["incident_id"] for row in result.evidence[0].rows}
    assert incident_ids == {"TT-1"}


def test_list_incident_history_masks_status_as_of_the_clock() -> None:
    """An incident's status reflects only what was known by as_of, like get_tickets."""
    backend = DuckDBBackend.from_dataframes(
        {"fact_tickets": pd.DataFrame([_ticket_row(parent_ticket_id=None)])}
    )

    result = list_incident_history(
        datetime(2026, 10, 30, 0, 0),
        datetime(2026, 10, 31, 0, 0),
        datetime(2026, 10, 30, 19, 15),
        backend=backend,
    )

    assert result.evidence[0].rows[0]["status"] == "Open"


def test_get_dispatches_masks_future_completion_fields() -> None:
    """A dispatch not yet completed at as_of has its completion sub-fields masked."""
    dispatches = pd.DataFrame(
        [
            {
                "dispatch_id": "D1",
                "ticket_id": "TT-1",
                "site_id": "MKC044",
                "work_type": "generator",
                "action_taken": None,
                "parts_replaced": None,
                "outcome": "Replaced optic",
                "tech_notes": "done",
                "dispatched_ts_local": datetime(2026, 10, 30, 18, 0),
                "arrived_ts_local": datetime(2026, 10, 30, 18, 30),
                "completed_ts_local": datetime(2026, 10, 30, 20, 0),
            }
        ]
    )
    backend = DuckDBBackend.from_dataframes({"fact_dispatches": dispatches})

    result = get_dispatches(datetime(2026, 10, 30, 19, 0), site_id="MKC044", backend=backend)

    row = result.evidence[0].rows[0]
    assert row["arrived_ts_local"] is not None
    assert row["completed_ts_local"] is None
    assert row["outcome"] is None
