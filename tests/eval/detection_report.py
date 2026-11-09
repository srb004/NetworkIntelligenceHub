"""Scores `nih.tools.detect` recall against the ground-truth incident answer key.

Where this sits in the flow:
    qih_telecom_synthetic_v1/eval/ground_truth_incidents.csv -> [this script]
    -> a printed recall table. This is the **only** file in the repo allowed
    to read `qih_telecom_synthetic_v1/eval/` (CLAUDE.md Sec 2, rule 2) -- it
    reads the CSV directly with pandas, never via `nih.data`/`TABLE_MAP`
    (which deliberately has no `nih_eval` entry at all).

What it does:
    For each of the 15 ground-truth incidents, picks an `as_of` just inside
    its impact window, runs `detect_anomalies` + `group_incidents` against
    real Databricks data at that instant, and checks whether any candidate
    incident's site_ids (or, for a pure CSR/link-grain cluster with no
    resolved site, its ring) overlaps the incident's `impacted_sites`.
    Prints one row per incident plus a recall fraction.

Key domain notes:
    - Two incidents are **expected non-detections**, not misses: INC-1009
      ("Expected event load - no fault", correct_action=ACT-MONITOR-01,
      actions_to_avoid=ACT-STEER-01) and INC-1017 ("Mains failure - no
      service impact") are both deliberately negative controls in the answer
      key -- `group_incidents` is *designed* to classify these as
      informational, not a candidate incident (see its "INC-1009 look-alike"
      rule). They're excluded from the recall denominator and reported
      separately.
    - INC-1010 (AMF/MME core overload) has `impacted_sites="ALL"` -- not a
      site list. `group_incidents` catches this via its market-wide merge
      (anomalies spanning `MARKET_WIDE_RING_THRESHOLD`+ rings at once), so
      this incident is scored by `scope == "market"`, not by site overlap.

Run via `just detection-report` (`cd backend && uv run python
../tests/eval/detection_report.py`).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from nih.config.logging import setup_logging
from nih.config.settings import Settings, get_settings
from nih.data import dialect
from nih.data.base import DataBackend
from nih.data.databricks import DatabricksBackend
from nih.tools.detect import detect_anomalies, group_incidents

logger = logging.getLogger(__name__)

_EVAL_CSV = (
    Path(__file__).resolve().parent.parent.parent
    / "qih_telecom_synthetic_v1"
    / "eval"
    / "ground_truth_incidents.csv"
)

# Negative-control incidents: the answer key itself states there is no real
# fault, so a correct detector must NOT raise a candidate incident for them.
_EXPECTED_NON_DETECTIONS = {"INC-1009", "INC-1017"}

# Ground-truth incidents whose impacted_sites is the literal "ALL" (a
# market-wide fault, not a site list) -- scored by scope=="market" instead
# of site overlap.
_MARKET_WIDE_INCIDENTS = {"INC-1010"}

# How far before each incident's impact *end* to set as_of. Anchored to the
# end, not the start: several ground-truth windows cover a slower-building
# event (e.g. INC-1001's mains-failure-to-cells-OOS window is 13:20-18:40,
# but cells don't actually go out of service until 16:35) -- by the end of
# the window the degradation is reliably at its most visible.
_DEFAULT_OFFSET_MINUTES = 15


def _pick_as_of(impact_start: datetime, impact_end: datetime) -> datetime:
    """An as_of inside `[impact_start, impact_end]`, offset back from the end."""
    candidate = impact_end - timedelta(minutes=_DEFAULT_OFFSET_MINUTES)
    if candidate <= impact_start:
        candidate = impact_start + (impact_end - impact_start) / 2
    return candidate


def _resolve_rings(site_ids: list[str], backend: DataBackend) -> dict[str, str]:
    """Site id -> ring id, via `dim_site` (used only to match a pure-CSR cluster)."""
    if not site_ids:
        return {}
    where_sql, params = dialect.in_clause("site_id", site_ids, "site")
    df = backend.query(
        f"SELECT site_id, ring_id FROM {backend.table('dim_site')} WHERE {where_sql}", params
    )
    return dict(zip(df["site_id"], df["ring_id"], strict=True))


def _load_ground_truth() -> pd.DataFrame:
    """Read the answer key CSV directly (never through `nih.data`)."""
    df = pd.read_csv(_EVAL_CSV)
    df["impact_start_local"] = pd.to_datetime(df["impact_start_local"])
    df["impact_end_local"] = pd.to_datetime(df["impact_end_local"])
    return df


def score_incident(row: pd.Series, backend: DataBackend) -> dict[str, object]:
    """Run detection for one ground-truth incident and classify the outcome.

    Args:
        row: One row of `ground_truth_incidents.csv`.
        backend: Connected `DataBackend` (real Databricks in production use).

    Returns:
        A dict of reportable fields: incident_id, title, as_of, status,
        matched_sites, and a free-text note.
    """
    incident_id = row["incident_id"]
    is_market_wide = incident_id in _MARKET_WIDE_INCIDENTS
    impacted_sites = [] if is_market_wide else str(row["impacted_sites"]).split(",")
    impact_start = row["impact_start_local"].to_pydatetime()
    impact_end = row["impact_end_local"].to_pydatetime()
    as_of = _pick_as_of(impact_start, impact_end)

    anomalies = detect_anomalies(as_of, backend=backend)
    incidents, informational = group_incidents(anomalies, as_of, backend=backend)

    impacted_set = set(impacted_sites)
    matched: list[str] = []
    if is_market_wide:
        market = next((i for i in incidents if i.scope == "market"), None)
        if market is not None:
            matched = [f"market (rings {','.join(market.rings)})"]
    else:
        for incident in incidents:
            overlap = impacted_set & set(incident.site_ids)
            if overlap:
                matched.extend(sorted(overlap))
                continue
            if not incident.site_ids and incident.ring_id:
                # A pure CSR/link-grain cluster with no resolved site: fall
                # back to ring membership so a real detection isn't
                # miscounted as a miss merely because no site-grain KPI
                # co-occurred.
                rings = _resolve_rings(impacted_sites, backend)
                if any(rings.get(site) == incident.ring_id for site in impacted_sites):
                    matched.extend(impacted_sites)

    detected = bool(matched)

    if incident_id in _EXPECTED_NON_DETECTIONS:
        status = "EXPECTED-NO-INCIDENT" if not detected else "FALSE-POSITIVE"
        note = "negative control (answer key: no real fault)"
    else:
        status = "DETECTED" if detected else "MISSED"
        note = ""

    return {
        "incident_id": incident_id,
        "title": row["title"],
        "as_of": as_of,
        "status": status,
        "matched_sites": ",".join(sorted(set(matched))),
        "note": note,
    }


def run_detection_report(settings: Settings | None = None) -> list[dict[str, object]]:
    """Score every ground-truth incident and return the per-row results."""
    settings = settings or get_settings()
    ground_truth = _load_ground_truth()
    backend = DatabricksBackend(settings)
    try:
        return [score_incident(row, backend) for _, row in ground_truth.iterrows()]
    finally:
        backend.close()


def _print_report(results: list[dict[str, object]]) -> None:
    """Print the per-incident table plus a recall summary."""
    header = f"{'incident_id':<10} {'status':<22} {'as_of':<17} {'title':<48} note"
    print(header)
    print("-" * len(header))
    for r in results:
        as_of_val = r["as_of"]
        as_of_str = as_of_val.strftime("%Y-%m-%d %H:%M") if isinstance(as_of_val, datetime) else ""
        print(
            f"{r['incident_id']:<10} {r['status']:<22} {as_of_str:<17} "
            f"{str(r['title']):<48} {r['note']}"
        )
        if r["matched_sites"]:
            print(f"{'':<10} {'':<22} {'':<17} matched_sites: {r['matched_sites']}")

    scored = [r for r in results if r["status"] in ("DETECTED", "MISSED")]
    hits = sum(1 for r in scored if r["status"] == "DETECTED")
    excluded = [r for r in results if r not in scored]
    print()
    print(f"Recall: {hits}/{len(scored)} real-fault incidents detected")
    if excluded:
        print(
            f"Excluded from recall (expected non-detections / out-of-scope): "
            f"{', '.join(str(r['incident_id']) for r in excluded)}"
        )


def main() -> None:
    """CLI entrypoint: `uv run python tests/eval/detection_report.py`."""
    setup_logging(get_settings().log_level)
    results = run_detection_report()
    _print_report(results)


if __name__ == "__main__":
    main()
