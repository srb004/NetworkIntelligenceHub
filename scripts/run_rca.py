"""Run one RCA investigation from the command line: `just rca --question ... --as-of ...`.

Where this sits in the flow:
    nih.agents.graph (the compiled RCA `StateGraph`) -> [this script] -> the
    terminal (live trace, then the markdown report) and
    `backend/data/runs/<timestamp>.json` (the full result, gitignored).

What it does:
    Streams the investigation live (`stream_mode=["custom", "values"]`):
    prints one line per `TraceEvent` as each node/tool call happens, then
    once the graph reaches `END`, prints the generated markdown report and
    saves the full `InvestigationState` as JSON for later inspection.

Key domain notes:
    - Takes only `question` and `as_of` as arguments. It must never read
      `qih_telecom_synthetic_v1/eval/` -- the runner has no access to, and
      makes no use of, the answer key (CLAUDE.md hard rule 2).
    - `data/runs/` is resolved relative to the current working directory
      (every `just` recipe `cd`s into `backend/` first), matching
      `Settings.parquet_dir`/`kb_index_dir`'s own CWD-relative convention.
"""

from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime
from pathlib import Path

from nih.agents.graph import build_graph
from nih.agents.state import InvestigationState, RequestContext
from nih.config.logging import setup_logging
from nih.config.settings import get_settings

logger = logging.getLogger(__name__)

_RUNS_DIR = Path("data/runs")
_AS_OF_FORMAT = "%Y-%m-%d %H:%M"


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse command-line arguments."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--question", required=True, help="The free-text question to investigate.")
    parser.add_argument(
        "--as-of",
        required=True,
        help='Replay clock, local time, e.g. "2026-10-30 19:15".',
    )
    return parser.parse_args(argv)


def _print_trace_event(event: dict[str, object]) -> None:
    """Print one streamed `TraceEvent` dict as a single line."""
    print(f"[{event['ts']}] {event['node']:<20} {event['kind']:<10} {event['message']}")


def _save_result(result: InvestigationState) -> Path:
    """Save the full investigation result as JSON under `data/runs/`."""
    _RUNS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = _RUNS_DIR / f"{datetime.now():%Y%m%dT%H%M%S}.json"
    out_path.write_text(json.dumps(result.model_dump(mode="json"), indent=2), encoding="utf-8")
    return out_path


def run_rca(question: str, as_of: datetime) -> InvestigationState:
    """Run one investigation, printing the live trace as it streams.

    Args:
        question: The free-text question to investigate.
        as_of: Replay clock; no tool reads data after this instant.

    Returns:
        The final `InvestigationState`.
    """
    graph = build_graph()
    initial = InvestigationState(request=RequestContext(question=question, as_of=as_of))

    final_values: dict[str, object] | None = None
    for mode, chunk in graph.stream(initial, stream_mode=["custom", "values"]):
        if mode == "custom":
            _print_trace_event(chunk)  # type: ignore[arg-type]
        else:
            final_values = chunk  # type: ignore[assignment]

    if final_values is None:
        raise RuntimeError("graph produced no final state")
    return InvestigationState.model_validate(final_values)


def main(argv: list[str] | None = None) -> None:
    """CLI entrypoint: `uv run python ../scripts/run_rca.py --question ... --as-of ...`."""
    args = _parse_args(argv)
    setup_logging(get_settings().log_level)
    as_of = datetime.strptime(args.as_of, _AS_OF_FORMAT)

    result = run_rca(args.question, as_of)

    print()
    if result.report is not None:
        print(result.report.markdown)
    else:
        print("(no report was generated)")

    out_path = _save_result(result)
    print(f"\nFull result saved to {out_path}")


if __name__ == "__main__":
    main()
