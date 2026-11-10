"""Tests for nih.agents.timeline: deterministic timeline + tool-call conclusions.

No LLM/data backend -- builds synthetic `Evidence`/`Finding` fixtures directly.
"""

from __future__ import annotations

from datetime import datetime

from nih.agents.state import Finding, TimelineEntry
from nih.agents.timeline import build_timeline, conclusion_from_evidence, validate_timeline_entries
from nih.tools.evidence import Evidence, TimeWindow

AS_OF = datetime(2026, 10, 30, 19, 15)


def _ev(
    evidence_id: str,
    tool_name: str,
    rows: list[dict[str, object]],
    time_window: TimeWindow | None = None,
) -> Evidence:
    return Evidence(
        evidence_id=evidence_id,
        tool_name=tool_name,
        title="t",
        summary="s",
        rows=rows,
        row_count=len(rows),
        columns=list(rows[0]) if rows else [],
        source_tables=[],
        time_window=time_window,
        as_of=AS_OF,
        generated_at=AS_OF,
    )


def _finding(evidence_id: str, claim: str) -> Finding:
    return Finding(
        finding_id="f1",
        agent_name="change_agent",
        claim=claim,
        evidence_ids=[evidence_id],
        direction="supports",
        subject="R3",
        confidence=0.9,
    )


def test_build_timeline_picks_the_row_the_claim_names_not_the_latest_row() -> None:
    """Regression: an evidence item spanning several changes must use the ONE
    row the citing claim is actually about, not whichever row is most recent."""
    evidence = {
        "chg": _ev(
            "chg",
            "get_recent_changes",
            [
                {"change_id": "CHG-1027-014", "actual_start_local": datetime(2026, 10, 27, 1, 8)},
                {"change_id": "CHG-OTHER", "actual_start_local": datetime(2026, 10, 29, 2, 3)},
            ],
        )
    }
    findings = [_finding("chg", "CHG-1027-014 upgraded the ring's CSRs to a new build")]

    timeline = build_timeline(evidence, findings, ["chg"])

    assert len(timeline) == 1
    assert timeline[0].ts_local == datetime(2026, 10, 27, 1, 8)


def test_build_timeline_falls_back_to_most_recent_row_with_no_matching_claim() -> None:
    evidence = {
        "chg": _ev(
            "chg",
            "get_recent_changes",
            [
                {"change_id": "CHG-A", "actual_start_local": datetime(2026, 10, 27, 1, 8)},
                {"change_id": "CHG-B", "actual_start_local": datetime(2026, 10, 29, 2, 3)},
            ],
        )
    }

    timeline = build_timeline(evidence, [], ["chg"])

    assert len(timeline) == 1
    assert timeline[0].ts_local == datetime(2026, 10, 29, 2, 3)


def test_build_timeline_uses_compare_rings_time_window_end() -> None:
    """The comparison describes the state AT the end of its window, not its start."""
    window = TimeWindow(start=datetime(2026, 10, 30, 18, 30), end=datetime(2026, 10, 30, 19, 15))
    evidence = {"cr": _ev("cr", "compare_rings", [{"node_id": "A"}], time_window=window)}

    timeline = build_timeline(evidence, [], ["cr"])

    assert len(timeline) == 1
    assert timeline[0].ts_local == window.end


def test_build_timeline_skips_evidence_with_no_registered_event_time_column() -> None:
    evidence = {"kb": _ev("kb", "search_knowledge", [{"doc_id": "KV-001", "score": 0.9}])}

    timeline = build_timeline(evidence, [], ["kb"])

    assert timeline == []


def test_build_timeline_never_uses_the_evidence_ids_as_of_suffix() -> None:
    """The old bug: copying the composite evidence_id's trailing as_of timestamp."""
    evidence = {
        "get_recent_changes:rings R3:2026-10-30T19:15:00": _ev(
            "get_recent_changes:rings R3:2026-10-30T19:15:00",
            "get_recent_changes",
            [{"change_id": "CHG-X", "actual_start_local": datetime(2026, 10, 27, 1, 8)}],
        )
    }

    timeline = build_timeline(evidence, [], list(evidence))

    assert timeline[0].ts_local == datetime(2026, 10, 27, 1, 8)
    assert timeline[0].ts_local != AS_OF


def test_conclusion_from_evidence_joins_summaries() -> None:
    items = [_ev("a", "compare_rings", [{}]), _ev("b", "compare_rings", [{}])]
    items[0] = items[0].model_copy(update={"summary": "R3: mean loss 2.9%"})
    items[1] = items[1].model_copy(update={"summary": "R4: mean loss 0.01%"})

    assert conclusion_from_evidence(items) == "R3: mean loss 2.9%; R4: mean loss 0.01%"


def test_conclusion_from_evidence_empty() -> None:
    assert conclusion_from_evidence([]) is None


def test_validate_timeline_entries_drops_entries_citing_unknown_evidence() -> None:
    entries = [TimelineEntry(ts_local=AS_OF, description="d", evidence_ids=["missing"])]

    assert validate_timeline_entries(entries, {}) == []


def test_validate_timeline_entries_keeps_internally_consistent_entries() -> None:
    evidence = {
        "chg": _ev(
            "chg",
            "get_recent_changes",
            [{"change_id": "CHG-1027-014", "actual_start_local": datetime(2026, 10, 27, 1, 8)}],
        )
    }
    entries = [
        TimelineEntry(
            ts_local=datetime(2026, 10, 27, 1, 8),
            description="CHG-1027-014 upgraded the build",
            evidence_ids=["chg"],
        )
    ]

    assert validate_timeline_entries(entries, evidence) == entries


def test_validate_timeline_entries_drops_a_wrong_timestamp() -> None:
    evidence = {
        "chg": _ev(
            "chg",
            "get_recent_changes",
            [{"change_id": "CHG-1027-014", "actual_start_local": datetime(2026, 10, 27, 1, 8)}],
        )
    }
    entries = [
        TimelineEntry(
            ts_local=datetime(2026, 10, 30, 19, 15),  # wrong -- the as_of stamp, not the real time
            description="CHG-1027-014 upgraded the build",
            evidence_ids=["chg"],
        )
    ]

    assert validate_timeline_entries(entries, evidence) == []
