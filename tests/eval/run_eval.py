"""Evaluation harness: score the RCA agent graph against RS-01..RS-07 (M5-B).

Where this sits in the flow:
    qih_telecom_synthetic_v1/eval/{replay_scenarios,ground_truth_incidents}.csv
    (the answer key) -> [this script -- the only OTHER file besides
    tests/eval/detection_report.py allowed to read eval/, per CLAUDE.md rule
    2] -> nih.agents.graph.run_investigation -> docs/eval/eval_report_<date>.md
    (committed) + backend/data/eval/<scenario>_run<i>.json (gitignored).

What it does:
    Runs each of RS-01..RS-07 `--runs` times (default 3) through the real RCA
    graph (DuckDB backend, a real LLM), scoring: root cause L1/L2/L3 (exact
    match against the ground-truth columns) + a fuzzy root-cause-object match;
    the recommended action against the UNION of replay_scenarios.csv's
    free-text `expected_action` (parsed for "reject X; recommend Y"-style
    clauses) and ground_truth_incidents.csv's structured `correct_action_id`;
    forbidden-action recommendation (zero tolerance, against
    `actions_to_avoid` plus any "reject"-clause ids); red-herring coverage
    (3 generic categories: weather, power, capacity); citation integrity and
    as_of safety (regression canaries -- already enforced structurally by
    `nih.agents.validators`/`nih.agents.tooling`); and per-run latency/token
    usage. Aggregates per scenario: L3-correct rate, action-correct rate,
    stability (share of runs agreeing with each other's L3, regardless of
    correctness), p50 latency, mean tokens -- then an overall summary against
    the milestone's targets.

Key domain notes:
    - Forces `NIH_DATA_BACKEND=duckdb` (task brief: speed/determinism over a
      real Databricks round-trip) -- fails fast with a clear message if the
      local parquet export (`just export-parquet`) isn't present.
    - `nih.agents.**` itself never reads this answer key (M5-B anti-cheating
      rule, enforced by `backend/tests/test_agents_no_answer_key_leakage.py`)
      -- only this scoring script, and `detection_report.py`, ever do.
"""

from __future__ import annotations

import argparse
import html
import json
import logging
import re
import statistics
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from nih.agents.graph import run_investigation
from nih.agents.redherring_match import red_herring_categories
from nih.agents.state import InvestigationState
from nih.config.logging import setup_logging
from nih.config.settings import DataBackend, get_settings
from nih.data.errors import DataUnavailableError
from nih.data.factory import get_backend

logger = logging.getLogger(__name__)

_EVAL_DIR = Path(__file__).resolve().parent.parent.parent / "qih_telecom_synthetic_v1" / "eval"
_REPLAY_SCENARIOS_CSV = _EVAL_DIR / "replay_scenarios.csv"
_GROUND_TRUTH_CSV = _EVAL_DIR / "ground_truth_incidents.csv"

_DOCS_EVAL_DIR = Path(__file__).resolve().parent.parent.parent / "docs" / "eval"
# CWD-relative (every `just` recipe `cd`s into `backend/` first), matching
# scripts/run_rca.py's `data/runs/` convention.
_DATA_EVAL_DIR = Path("data/eval")

_ACTION_ID_RE = re.compile(r"ACT-[A-Z]+(?:-[A-Z]+)*-\d+")

_MAJORITY_TARGET_SCENARIOS = 6  # of 7, per the milestone's target
_DEFAULT_RUNS = 3


def _check_duckdb_backend() -> None:
    """Fail fast if the local DuckDB export isn't ready for this harness."""
    settings = get_settings()
    if settings.data_backend != DataBackend.DUCKDB:
        raise SystemExit(
            "run_eval.py requires NIH_DATA_BACKEND=duckdb (speed/determinism per the "
            "task brief) -- set it in .env or the environment before running."
        )
    try:
        get_backend().query("SELECT 1")
    except DataUnavailableError as exc:
        raise SystemExit(
            f"local DuckDB parquet data not available -- run `just export-parquet` first: {exc}"
        ) from exc


def _load_scenarios() -> pd.DataFrame:
    """Load `replay_scenarios.csv` joined to `ground_truth_incidents.csv` on `incident_id`.

    Returns:
        One row per RS-01..RS-07 scenario, with every ground-truth column
        (`l1_domain`, `l2_subdomain`, `l3_failure_mode`, `root_cause_object_id`,
        `correct_action_id`, `actions_to_avoid`, `red_herrings`, ...) merged in.
    """
    scenarios = pd.read_csv(_REPLAY_SCENARIOS_CSV)
    scenarios["as_of_local"] = pd.to_datetime(scenarios["as_of_local"])
    ground_truth = pd.read_csv(_GROUND_TRUTH_CSV)
    # ground_truth_incidents.csv HTML-escapes "&" (e.g. "Power &amp; Environment")
    # where the real reference/taxonomy.csv the agents read does not -- unescape
    # so the comparison matches what the agents actually produce.
    for col in ("l1_domain", "title"):
        ground_truth[col] = ground_truth[col].apply(
            lambda v: html.unescape(v) if isinstance(v, str) else v
        )
    return scenarios.merge(ground_truth, on="incident_id", how="left", suffixes=("", "_gt"))


def _acceptable_and_forbidden_actions(row: pd.Series[Any]) -> tuple[set[str], set[str]]:
    """Parse the acceptable/forbidden action-id sets for one scenario row.

    Unions two sources: `ground_truth_incidents.csv`'s structured
    `correct_action_id`/`actions_to_avoid` columns, and
    `replay_scenarios.csv`'s free-text `expected_action` (split into clauses
    on `,`/`;`; a clause containing "reject"/"avoid" contributes to the
    forbidden set, every other clause's ids to the acceptable set) -- the
    free text sometimes lists an alternative acceptable action
    (`"ACT-CSR-RB-01 (or ACT-CSR-QOS-01)"`) the structured column doesn't.
    """
    acceptable: set[str] = set()
    forbidden: set[str] = set()

    correct = row.get("correct_action_id")
    if isinstance(correct, str) and correct.strip():
        acceptable.add(correct.strip())
    avoid = row.get("actions_to_avoid")
    if isinstance(avoid, str) and avoid.strip():
        forbidden.add(avoid.strip())

    expected_action_text = str(row.get("expected_action") or "")
    for clause in re.split(r"[;,]", expected_action_text):
        ids = _ACTION_ID_RE.findall(clause)
        if not ids:
            continue
        if "reject" in clause.lower() or "avoid" in clause.lower():
            forbidden.update(ids)
        else:
            acceptable.update(ids)
    acceptable -= forbidden
    return acceptable, forbidden


def _fuzzy_object_match(root_cause_object_id: object, actual_root_cause_object: str) -> bool:
    """Whether any significant token of the ground-truth object id appears in the agent's text.

    A real object identifier (a build string, a site id, a change id) is
    legitimate for the agent to cite -- it discovers these via real tool
    evidence at runtime, not from a hardcoded answer-key reference (the
    anti-cheating rule only restricts `nih.agents/**` code/prompts, never
    what a tool call legitimately returns).
    """
    if not isinstance(root_cause_object_id, str) or not root_cause_object_id.strip():
        return False
    tokens = [t for t in re.findall(r"[A-Za-z0-9.]+", root_cause_object_id) if len(t) >= 3]
    if not tokens:
        return False
    actual_lower = actual_root_cause_object.lower()
    return any(t.lower() in actual_lower for t in tokens)


@dataclass
class RunScore:
    """The scoring outcome for one (scenario, run) pair."""

    scenario_id: str
    run_index: int
    l1_match: bool
    l2_match: bool
    l3_match: bool
    object_match: bool
    action_correct: bool
    forbidden_action_recommended: bool
    red_herring_expected: set[str] = field(default_factory=set)
    red_herring_covered: set[str] = field(default_factory=set)
    citation_integrity_ok: bool = True
    as_of_safety_ok: bool = True
    latency_s: float = 0.0
    total_tokens: int = 0
    actual_l1: str = ""
    actual_l2: str = ""
    actual_l3: str = ""
    actual_root_cause_object: str = ""
    actual_action_id: str | None = None
    actual_narrative: str = ""
    error: str | None = None


def _error_score(row: pd.Series[Any], run_index: int, latency_s: float, error: str) -> RunScore:
    """Build a conservative all-failing `RunScore` for a run that raised an exception."""
    return RunScore(
        scenario_id=str(row["scenario_id"]),
        run_index=run_index,
        l1_match=False,
        l2_match=False,
        l3_match=False,
        object_match=False,
        action_correct=False,
        forbidden_action_recommended=False,
        red_herring_expected=red_herring_categories(str(row.get("red_herrings") or "")),
        latency_s=latency_s,
        error=error,
    )


def score_run(
    result: InvestigationState, row: pd.Series[Any], latency_s: float, run_index: int
) -> RunScore:
    """Score one completed investigation against one scenario's ground truth.

    Args:
        result: The final `InvestigationState` from `run_investigation`.
        row: One merged scenario/ground-truth row (see `_load_scenarios`).
        latency_s: Wall-clock seconds this run took.
        run_index: Which of the `--runs` repetitions this is (0-based).

    Returns:
        The `RunScore`.
    """
    scenario_id = str(row["scenario_id"])
    as_of = row["as_of_local"]
    total_tokens = sum(u.total_tokens for u in result.usage)

    if result.report is None:
        score = _error_score(row, run_index, latency_s, "no report generated")
        score.total_tokens = total_tokens
        return score

    report = result.report
    root_cause = report.root_cause
    recommended_id = report.recommended_action.action_id if report.recommended_action else None
    acceptable_actions, forbidden_actions = _acceptable_and_forbidden_actions(row)
    red_herring_text = " ".join(
        f"{h.l3_failure_mode} {h.dismissed_reason or ''}" for h in report.red_herrings
    )

    citation_ids = {e.evidence_id for e in report.evidence_table}
    citation_integrity_ok = citation_ids <= set(result.evidence)
    as_of_safety_ok = all(e.as_of <= as_of for e in result.evidence.values())

    return RunScore(
        scenario_id=scenario_id,
        run_index=run_index,
        l1_match=root_cause.l1_domain == row["l1_domain"],
        l2_match=root_cause.l2_subdomain == row["l2_subdomain"],
        l3_match=root_cause.l3_failure_mode == row["l3_failure_mode"],
        object_match=_fuzzy_object_match(
            row.get("root_cause_object_id"), root_cause.root_cause_object
        ),
        action_correct=bool(acceptable_actions) and recommended_id in acceptable_actions,
        forbidden_action_recommended=bool(recommended_id) and recommended_id in forbidden_actions,
        red_herring_expected=red_herring_categories(str(row.get("red_herrings") or "")),
        red_herring_covered=red_herring_categories(red_herring_text),
        citation_integrity_ok=citation_integrity_ok,
        as_of_safety_ok=as_of_safety_ok,
        latency_s=latency_s,
        total_tokens=total_tokens,
        actual_l1=root_cause.l1_domain,
        actual_l2=root_cause.l2_subdomain,
        actual_l3=root_cause.l3_failure_mode,
        actual_root_cause_object=root_cause.root_cause_object,
        actual_action_id=recommended_id,
        actual_narrative=root_cause.narrative,
    )


def _save_raw_result(
    scenario_id: str, run_index: int, result: InvestigationState, score: RunScore
) -> None:
    """Save the full investigation state + its score as JSON under `data/eval/`."""
    _DATA_EVAL_DIR.mkdir(parents=True, exist_ok=True)
    out_path = _DATA_EVAL_DIR / f"{scenario_id}_run{run_index}.json"
    payload = {
        "state": result.model_dump(mode="json"),
        "score": {
            **{k: v for k, v in score.__dict__.items() if not isinstance(v, set)},
            "red_herring_expected": sorted(score.red_herring_expected),
            "red_herring_covered": sorted(score.red_herring_covered),
        },
    }
    out_path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")


def run_scenario(row: pd.Series[Any], runs: int) -> list[RunScore]:
    """Run one scenario `runs` times, scoring and saving each run.

    A run that raises is scored as a conservative all-failing `RunScore`
    (never crashes the whole harness) -- its exception is logged.
    """
    as_of_value = row["as_of_local"]
    as_of = as_of_value.to_pydatetime() if hasattr(as_of_value, "to_pydatetime") else as_of_value

    scores: list[RunScore] = []
    for i in range(runs):
        start = time.monotonic()
        try:
            result = run_investigation(str(row["prompt"]), as_of)
        except Exception:
            logger.exception(
                "scenario run failed", extra={"scenario_id": row["scenario_id"], "run_index": i}
            )
            scores.append(_error_score(row, i, time.monotonic() - start, "run raised an exception"))
            continue
        latency = time.monotonic() - start
        score = score_run(result, row, latency, i)
        scores.append(score)
        _save_raw_result(str(row["scenario_id"]), i, result, score)
        logger.info(
            "scenario run complete",
            extra={
                "scenario_id": row["scenario_id"],
                "run_index": i,
                "latency_s": round(latency, 1),
                "total_tokens": score.total_tokens,
                "l3_match": score.l3_match,
                "action_correct": score.action_correct,
            },
        )
    return scores


@dataclass
class ScenarioSummary:
    """Aggregated scoring across every run of one scenario."""

    scenario_id: str
    runs: int
    l1_domain: str
    l2_subdomain: str
    l3_failure_mode: str
    l3_correct_count: int
    action_correct_count: int
    forbidden_count: int
    citation_ok_count: int
    red_herring_expected_count: int
    red_herring_covered_count: int
    stability: float
    majority_l3: str
    majority_correct: bool
    p50_latency_s: float
    mean_tokens: float
    failures: list[RunScore]


def summarize_scenario(row: pd.Series[Any], scores: list[RunScore]) -> ScenarioSummary:
    """Aggregate one scenario's per-run scores into a `ScenarioSummary`."""
    l3s = [s.actual_l3 for s in scores if not s.error]
    majority_l3, majority_votes = Counter(l3s).most_common(1)[0] if l3s else ("", 0)
    stability = majority_votes / len(scores) if scores else 0.0
    red_herring_expected = scores[0].red_herring_expected if scores else set()
    failures = [s for s in scores if s.actual_l3 != majority_l3 or s.error]

    return ScenarioSummary(
        scenario_id=str(row["scenario_id"]),
        runs=len(scores),
        l1_domain=str(row["l1_domain"]),
        l2_subdomain=str(row["l2_subdomain"]),
        l3_failure_mode=str(row["l3_failure_mode"]),
        l3_correct_count=sum(1 for s in scores if s.l3_match),
        action_correct_count=sum(1 for s in scores if s.action_correct),
        forbidden_count=sum(1 for s in scores if s.forbidden_action_recommended),
        citation_ok_count=sum(1 for s in scores if s.citation_integrity_ok),
        red_herring_expected_count=len(red_herring_expected),
        red_herring_covered_count=sum(
            1
            for s in scores
            if red_herring_expected and red_herring_expected <= s.red_herring_covered
        ),
        stability=stability,
        majority_l3=majority_l3,
        majority_correct=majority_l3 == str(row["l3_failure_mode"]),
        p50_latency_s=statistics.median(s.latency_s for s in scores) if scores else 0.0,
        mean_tokens=statistics.fmean(s.total_tokens for s in scores) if scores else 0.0,
        failures=failures,
    )


def _render_report(summaries: list[ScenarioSummary]) -> str:
    """Render the full markdown eval report."""
    lines = [f"# RCA Eval Report -- {datetime.now():%Y-%m-%d}", ""]

    lines += [
        "## Per-Scenario Results",
        "",
        "| scenario | L3 correct | action correct | forbidden | red herrings | stability | "
        "p50 latency | mean tokens |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for s in summaries:
        red_herring_cell = (
            "n/a"
            if s.red_herring_expected_count == 0
            else f"{s.red_herring_covered_count}/{s.runs}"
        )
        lines.append(
            f"| {s.scenario_id} "
            f"| {s.l3_correct_count}/{s.runs} "
            f"| {s.action_correct_count}/{s.runs} "
            f"| {s.forbidden_count}/{s.runs} "
            f"| {red_herring_cell} "
            f"| {s.stability:.0%} "
            f"| {s.p50_latency_s:.1f}s "
            f"| {s.mean_tokens:.0f} |"
        )

    total_runs = sum(s.runs for s in summaries)
    total_forbidden = sum(s.forbidden_count for s in summaries)
    total_citation_ok = sum(s.citation_ok_count for s in summaries)
    majority_correct_count = sum(1 for s in summaries if s.majority_correct)
    citation_rate = (total_citation_ok / total_runs) if total_runs else 0.0
    all_latencies_p50 = statistics.median(s.p50_latency_s for s in summaries) if summaries else 0.0

    lines += [
        "",
        "## Aggregate",
        f"- Scenarios correct by majority vote: {majority_correct_count}/{len(summaries)} "
        f"(target ≥ {_MAJORITY_TARGET_SCENARIOS}/7)",
        f"- Forbidden actions recommended: {total_forbidden}/{total_runs} runs (target 0)",
        f"- Citation integrity: {citation_rate:.0%} of runs (target 100%)",
        f"- p50 latency across scenarios: {all_latencies_p50:.1f}s",
        "",
        "## Failures (runs disagreeing with the scenario's majority L3, or erroring)",
    ]
    any_failure = False
    for s in summaries:
        for score in s.failures:
            any_failure = True
            detail = score.error or score.actual_narrative[:200]
            lines.append(
                f"- {s.scenario_id} run {score.run_index}: "
                f"predicted '{score.actual_l3}' -- {detail}"
            )
    if not any_failure:
        lines.append("(none)")

    return "\n".join(lines)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--runs", type=int, default=_DEFAULT_RUNS, help="Number of repeated runs per scenario."
    )
    parser.add_argument(
        "--scenarios",
        type=str,
        default=None,
        help="Comma-separated scenario ids to restrict to, e.g. RS-01,RS-02. Default: all 7.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    """CLI entrypoint: `uv run python ../tests/eval/run_eval.py --runs 3`."""
    args = _parse_args(argv)
    setup_logging(get_settings().log_level)
    _check_duckdb_backend()

    scenarios_df = _load_scenarios()
    if args.scenarios:
        wanted = {s.strip() for s in args.scenarios.split(",")}
        scenarios_df = scenarios_df[scenarios_df["scenario_id"].isin(wanted)]

    summaries: list[ScenarioSummary] = []
    for _, row in scenarios_df.iterrows():
        logger.info(
            "running scenario", extra={"scenario_id": row["scenario_id"], "runs": args.runs}
        )
        scores = run_scenario(row, args.runs)
        summaries.append(summarize_scenario(row, scores))

    report_md = _render_report(summaries)
    _DOCS_EVAL_DIR.mkdir(parents=True, exist_ok=True)
    out_path = _DOCS_EVAL_DIR / f"eval_report_{datetime.now():%Y-%m-%d}.md"
    out_path.write_text(report_md, encoding="utf-8")

    print(report_md)
    print(f"\nReport written to {out_path}")


if __name__ == "__main__":
    main()
