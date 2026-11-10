"""Integration tests: the primary scenario (INC-1016) leakage checks against real data.

Where this sits in the flow:
    The milestone's core deliverable -- proving the as_of-safe tools
    reproduce the primary scenario incident's exact evidence chain against the real
    Databricks gold/silver tables (not fixtures), at the primary scenario replay cutoff
    `as_of = 2026-10-30 19:15` (local; 23:15 UTC).

What it does:
    Each test below is one of the six primary scenario leakage checks named in the M3-A
    task brief, plus a DuckDB/Databricks parity check over the same calls.

Key domain notes:
    - Requires the `CD_Cluster` OAuth profile to already be logged in
      (`databricks auth login --profile CD_Cluster`); skipped automatically
      if the connection can't be established.
    - The parity test additionally requires `just export-parquet` to have
      been run first; skipped if `data/parquet/_manifest.json` is missing.
"""

from __future__ import annotations

import re
from datetime import datetime

import pytest

from nih.config.settings import Settings
from nih.data.base import DataBackend
from nih.data.databricks import DatabricksBackend
from nih.data.duckdb_backend import DuckDBBackend
from nih.data.errors import DataUnavailableError
from nih.tools import changes, impact, transport
from nih.tools.evidence import TimeWindow

pytestmark = pytest.mark.integration

PRIMARY_SCENARIO_AS_OF = datetime(2026, 10, 30, 19, 15)
PRIMARY_SCENARIO_WINDOW = TimeWindow(
    start=datetime(2026, 10, 30, 18, 30), end=PRIMARY_SCENARIO_AS_OF
)
R3_VENUE_CSRS = ["CSR-MKC021", "CSR-MKC022", "CSR-MKC027", "CSR-MKC028"]
PRIMARY_SCENARIO_7_5_0_FOOTPRINT = {f"CSR-MKC0{n}" for n in range(21, 33)} | {
    "CSR-MKC009",
    "CSR-MKC010",
}


@pytest.fixture(scope="module")
def databricks_backend() -> DatabricksBackend:
    """A real Databricks connection via the CD_Cluster OAuth profile."""
    settings = Settings(_env_file=None, data_backend="databricks", query_cache_enabled=False)
    backend = DatabricksBackend(settings)
    try:
        backend.query("SELECT 1")
    except DataUnavailableError as exc:
        pytest.skip(f"Databricks not reachable (CD_Cluster profile not logged in?): {exc}")
    yield backend
    backend.close()


def test_primary_scenario_sw_footprint_7_5_0_returns_14_csrs(
    databricks_backend: DataBackend,
) -> None:
    """get_sw_footprint('7.5.0') at the primary scenario as_of returns the 14 expected
    CSRs."""
    result = changes.get_sw_footprint("7.5.0", PRIMARY_SCENARIO_AS_OF, backend=databricks_backend)

    node_ids = {row["node_id"] for row in result.evidence[0].rows}
    assert node_ids == PRIMARY_SCENARIO_7_5_0_FOOTPRINT


def test_primary_scenario_compare_rings_r3_worse_than_r4_at_comparable_util(
    databricks_backend: DataBackend,
) -> None:
    """R3's loss is far higher than R4's control at comparable utilisation."""
    result = transport.compare_rings(
        "R3",
        "R4",
        PRIMARY_SCENARIO_AS_OF,
        window=PRIMARY_SCENARIO_WINDOW,
        backend=databricks_backend,
    )

    r3_evidence, r4_evidence = result.evidence
    mean_loss_r3 = sum(r["loss_pct"] for r in r3_evidence.rows) / len(r3_evidence.rows)
    mean_loss_r4 = sum(r["loss_pct"] for r in r4_evidence.rows) / len(r4_evidence.rows)

    assert mean_loss_r3 > 1.0
    assert mean_loss_r4 < 0.1
    assert r3_evidence.verdict == "supports"


def test_primary_scenario_utilisation_history_17_oct_baseline_near_zero_loss(
    databricks_backend: DataBackend,
) -> None:
    """The same R3 venue CSRs carried high load on 17 Oct (pre-upgrade) with ~0% loss.

    The full 5-min series (4 CSRs x 5h) exceeds the 50-row evidence cap, so
    this asserts against `Evidence.summary`, which `transport.utilisation_history`
    always computes from the uncapped DataFrame (see nih.tools.evidence's
    row-cap design) -- not `Evidence.rows`.
    """
    window = TimeWindow(start=datetime(2026, 10, 17, 18, 0), end=datetime(2026, 10, 17, 23, 0))

    result = transport.utilisation_history(
        R3_VENUE_CSRS, PRIMARY_SCENARIO_AS_OF, window, backend=databricks_backend
    )

    evidence = result.evidence[0]
    assert evidence.row_count > 50  # confirms this is really exercising the cap
    match = re.search(r"max util (\d+\.\d+)%, max loss (\d+\.\d+)%", evidence.summary)
    assert match is not None, evidence.summary
    max_util, max_loss = float(match.group(1)), float(match.group(2))
    assert max_util > 80.0
    assert max_loss < 0.1


def test_primary_scenario_recent_changes_includes_1027_excludes_1030_and_1031(
    databricks_backend: DataBackend,
) -> None:
    """get_recent_changes for R3 includes the rollout, excludes the later same-night changes."""
    result = changes.get_recent_changes(
        PRIMARY_SCENARIO_AS_OF, ring_ids=["R3"], lookback_days=7, backend=databricks_backend
    )

    change_ids = {row["change_id"] for row in result.evidence[0].rows}
    assert "CHG-1027-014" in change_ids
    assert "CHG-1030-E01" not in change_ids
    assert "CHG-1031-E02" not in change_ids


def test_primary_scenario_no_ticket_leaks_ki7712_before_the_vendor_tac_note(
    databricks_backend: DataBackend,
) -> None:
    """No visible ticket field contains the KI-7712/vendor-TAC match at the primary
    scenario as_of."""
    result = impact.get_tickets(PRIMARY_SCENARIO_AS_OF, ring_id="R3", backend=databricks_backend)

    for row in result.evidence[0].rows:
        text = " ".join(
            str(row.get(field) or "") for field in ("title", "description", "work_notes")
        )
        assert "7712" not in text, f"ticket {row['ticket_id']} leaked KI-7712 before it happened"


def test_primary_scenario_sw_state_rollback_visible_after_the_fact(
    databricks_backend: DataBackend,
) -> None:
    """get_sw_state(MKC021) at 2026-10-31 04:00 shows the rollback already happened."""
    result = changes.get_sw_state(
        ["CSR-MKC021"], datetime(2026, 10, 31, 4, 0), backend=databricks_backend
    )

    assert result.evidence[0].rows[0]["sw_build"] == "7.4.2"


@pytest.fixture(scope="module")
def duckdb_backend() -> DuckDBBackend:
    """The DuckDB offline backend over the parquet export (skipped if absent)."""
    settings = Settings(_env_file=None, data_backend="duckdb", query_cache_enabled=False)
    manifest = settings.parquet_dir / "_manifest.json"
    if not manifest.exists():
        pytest.skip(
            f"no parquet export found at {settings.parquet_dir} -- run `just export-parquet`"
        )
    backend = DuckDBBackend(settings)
    yield backend
    backend.close()


def test_parity_primary_scenario_calls_match_databricks_and_duckdb(
    databricks_backend: DataBackend, duckdb_backend: DataBackend
) -> None:
    """The same 5 primary scenario tool calls return matching results on both backends."""
    dbx_footprint = changes.get_sw_footprint(
        "7.5.0", PRIMARY_SCENARIO_AS_OF, backend=databricks_backend
    )
    duck_footprint = changes.get_sw_footprint(
        "7.5.0", PRIMARY_SCENARIO_AS_OF, backend=duckdb_backend
    )
    assert {r["node_id"] for r in dbx_footprint.evidence[0].rows} == {
        r["node_id"] for r in duck_footprint.evidence[0].rows
    }

    dbx_changes = changes.get_recent_changes(
        PRIMARY_SCENARIO_AS_OF, ring_ids=["R3"], lookback_days=7, backend=databricks_backend
    )
    duck_changes = changes.get_recent_changes(
        PRIMARY_SCENARIO_AS_OF, ring_ids=["R3"], lookback_days=7, backend=duckdb_backend
    )
    assert {r["change_id"] for r in dbx_changes.evidence[0].rows} == {
        r["change_id"] for r in duck_changes.evidence[0].rows
    }

    dbx_rollback = changes.get_sw_state(
        ["CSR-MKC021"], datetime(2026, 10, 31, 4, 0), backend=databricks_backend
    )
    duck_rollback = changes.get_sw_state(
        ["CSR-MKC021"], datetime(2026, 10, 31, 4, 0), backend=duckdb_backend
    )
    assert (
        dbx_rollback.evidence[0].rows[0]["sw_build"]
        == duck_rollback.evidence[0].rows[0]["sw_build"]
    )

    dbx_rings = transport.compare_rings(
        "R3",
        "R4",
        PRIMARY_SCENARIO_AS_OF,
        window=PRIMARY_SCENARIO_WINDOW,
        backend=databricks_backend,
    )
    duck_rings = transport.compare_rings(
        "R3", "R4", PRIMARY_SCENARIO_AS_OF, window=PRIMARY_SCENARIO_WINDOW, backend=duckdb_backend
    )
    dbx_r3_mean = sum(r["loss_pct"] for r in dbx_rings.evidence[0].rows) / len(
        dbx_rings.evidence[0].rows
    )
    duck_r3_mean = sum(r["loss_pct"] for r in duck_rings.evidence[0].rows) / len(
        duck_rings.evidence[0].rows
    )
    assert dbx_r3_mean == pytest.approx(duck_r3_mean, abs=0.01)

    dbx_util_history = transport.utilisation_history(
        R3_VENUE_CSRS,
        PRIMARY_SCENARIO_AS_OF,
        TimeWindow(start=datetime(2026, 10, 17, 18, 0), end=datetime(2026, 10, 17, 23, 0)),
        backend=databricks_backend,
    )
    duck_util_history = transport.utilisation_history(
        R3_VENUE_CSRS,
        PRIMARY_SCENARIO_AS_OF,
        TimeWindow(start=datetime(2026, 10, 17, 18, 0), end=datetime(2026, 10, 17, 23, 0)),
        backend=duckdb_backend,
    )
    assert dbx_util_history.evidence[0].row_count == duck_util_history.evidence[0].row_count
