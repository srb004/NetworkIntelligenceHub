"""anti-leakage guard: `backend/src/nih/agents/**` must never contain answer-key specifics.

Where this sits in the flow:
    CI/`just test` -> [this scanner] -> fails the build if any code or prompt under
    `nih.agents` references a specific incident/scenario/site/change/build/ring id --
    those only exist in `qih_telecom_synthetic_v1/eval/`'s answer key or the primary scenario
    narrative's own specifics, and the agents must reason generally, not memorize
    them (CLAUDE.md hard rule 2; M5-B anti-leakage rule).

What it does:
    Walks every `.py`/`.md` file under `agents/`, flags any line matching one of the
    forbidden patterns (incident ids, scenario ids, specific site ids, change ids,
    known-issue ids, ring ids, the two primary scenario software-build strings). A line can
    document a justified exception with a trailing `# allow-answer-key-pattern:
    <reason>` comment -- none exist today, but the mechanism is here for a future
    legitimate case (e.g. citing a real taxonomy/action-catalog id, which is
    reference data, not answer-key data, and wouldn't need one in the first place).
"""

from __future__ import annotations

import re
from pathlib import Path

_AGENTS_DIR = Path(__file__).resolve().parent.parent / "src" / "nih" / "agents"

_FORBIDDEN_PATTERNS: dict[str, re.Pattern[str]] = {
    "incident_id": re.compile(r"INC-\d+"),
    "scenario_id": re.compile(r"RS-\d+"),
    "site_id": re.compile(r"MKC\d{3}"),
    "change_id": re.compile(r"CHG-\d"),
    "known_issue_id": re.compile(r"KI-\d+"),
    "ring_id": re.compile(r"\bR[1-5]\b"),
    "build_7_5_0": re.compile(r"7\.5\.0"),
    "build_7_4_2": re.compile(r"7\.4\.2"),
}

_ALLOW_COMMENT_RE = re.compile(r"#\s*allow-answer-key-pattern\s*:\s*\S")


def _scan_file(path: Path) -> list[str]:
    """Return one formatted violation string per forbidden-pattern hit in `path`."""
    violations: list[str] = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if _ALLOW_COMMENT_RE.search(line):
            continue
        for pattern_name, pattern in _FORBIDDEN_PATTERNS.items():
            if pattern.search(line):
                violations.append(f"{path.name}:{lineno} [{pattern_name}] {line.strip()}")
    return violations


def test_agents_code_and_prompts_contain_no_answer_key_identifiers() -> None:
    """No `.py`/`.md` file under `nih.agents` may reference a specific answer-key identifier."""
    files = sorted(_AGENTS_DIR.rglob("*.py")) + sorted(_AGENTS_DIR.rglob("*.md"))
    assert files, f"expected to find agents/** files under {_AGENTS_DIR}"

    violations = [v for path in files for v in _scan_file(path)]

    assert not violations, (
        "answer-key-specific identifiers found in backend/src/nih/agents/** "
        "(generalize the example, or add a documented '# allow-answer-key-pattern: "
        "<reason>' exception if truly justified):\n" + "\n".join(violations)
    )
