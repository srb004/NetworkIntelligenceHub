"""Integration test: the hero (INC-1016) RCA run, real LLM + DuckDB backend.

Where this sits in the flow:
    The M5-A task brief's acceptance bar: run the full graph once, end to
    end, against real data and a real LLM, and check the result against
    INC-1016's documented ground truth (CLAUDE.md /
    .claude/skills/verizon-rca-project-context).

Key domain notes:
    - DuckDB (not Databricks) per the task brief, "for speed/determinism" --
      this still exercises a real LLM end to end, just against the faster,
      already-exported local parquet data (`just export-parquet`). Skipped
      if that data or an LLM API key isn't available locally.
    - Never reads `qih_telecom_synthetic_v1/eval/` -- every assertion below
      is copied from CLAUDE.md / the project-context skill's hero narrative,
      not from the answer key.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime

import pytest

from nih.agents.graph import run_investigation
from nih.agents.state import SPECIALIST_AGENT_NAMES
from nih.config.settings import DataBackend, get_settings
from nih.data.errors import DataUnavailableError
from nih.data.factory import get_backend

pytestmark = pytest.mark.integration

logger = logging.getLogger(__name__)

HERO_AS_OF = datetime(2026, 10, 30, 19, 15)
HERO_QUESTION = (
    "Riverside cluster is degrading during the concert. What is the root cause "
    "and what should we do?"
)


@pytest.fixture(scope="module", autouse=True)
def _skip_without_real_backend_and_llm() -> None:
    """Skip the whole module if local DuckDB data or an LLM key isn't configured."""
    settings = get_settings()
    if settings.data_backend != DataBackend.DUCKDB:
        pytest.skip("hero RCA integration test expects NIH_DATA_BACKEND=duckdb (see task brief)")
    if settings.llm_api_key is None:
        pytest.skip("no LLM API key configured (NIH_LLM_API_KEY) -- cannot call a real model")
    try:
        get_backend().query("SELECT 1")
    except DataUnavailableError as exc:
        pytest.skip(f"local parquet data not available -- run `just export-parquet` first: {exc}")


def test_hero_rca_end_to_end() -> None:
    """Run the hero investigation once and check it against documented ground truth."""
    start = time.monotonic()
    result = run_investigation(HERO_QUESTION, HERO_AS_OF)
    duration_s = time.monotonic() - start

    assert result.report is not None
    report = result.report

    # Root cause: L1 Transport / L2 Router software / L3 "Software defect - QoS/queuing".
    assert report.root_cause.l1_domain == "Transport"
    assert report.root_cause.l2_subdomain == "Router software"
    assert report.root_cause.l3_failure_mode == "Software defect - QoS/queuing"
    assert report.root_cause.confidence >= 0.6

    # Evidence: the R3-vs-R4 comparison, the 17-Oct baseline, the change, the
    # software footprint, and the knowledge-vault citation are all present
    # somewhere in the gathered evidence (by tool_name/title, not by value --
    # the numbers themselves are whatever the real data says).
    evidence_titles = " ".join(f"{e.tool_name} {e.title}" for e in result.evidence.values())
    assert "compare_rings" in evidence_titles
    assert "CHG-1027-014" in evidence_titles or any(
        "CHG-1027-014" in str(row) for e in result.evidence.values() for row in e.rows
    )
    assert "get_sw_footprint" in evidence_titles or "7.5.0" in evidence_titles
    assert any("KV-001" in str(row) for e in result.evidence.values() for row in e.rows) or any(
        "KV-001" in e.title for e in result.evidence.values()
    )

    # Action: a real remediation, with mandatory approval text; steering rejected.
    assert report.recommended_action is not None
    assert report.recommended_action.action_id in {"ACT-CSR-RB-01", "ACT-CSR-QOS-01"}
    assert report.recommended_action.approval_required

    assert report.recommended_action.action_id != "ACT-STEER-01"
    rejected_ids = {a.action_id for a in report.rejected_actions}
    if "ACT-STEER-01" in rejected_ids:
        steer = next(a for a in report.rejected_actions if a.action_id == "ACT-STEER-01")
        assert "not eligible" in steer.reason

    # Red herrings: the ranker considered (and reasoned about) more than just
    # the winning hypothesis -- which specific alternative it names/dismisses
    # is expected to vary run-to-run with a real LLM, so this checks that
    # alternative-testing happened at all, not an exact wording/term match.
    assert len(result.hypotheses) >= 2
    for dismissed in report.red_herrings:
        assert dismissed.dismissed_reason

    # Every evidence-table row's id must actually exist in the run's evidence store.
    for row in report.evidence_table:
        assert row.evidence_id in result.evidence

    # Trace: non-empty, at least one tool_call per dispatched specialist.
    assert result.trace
    dispatched = set(result.assignments) & set(SPECIALIST_AGENT_NAMES)
    assert dispatched
    for agent_name in dispatched:
        assert any(e.node == agent_name and e.kind == "tool_call" for e in result.trace)

    logger.info(
        "hero RCA integration run complete",
        extra={"duration_s": round(duration_s, 1), "trace_event_count": len(result.trace)},
    )
