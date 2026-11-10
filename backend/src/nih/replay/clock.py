"""The replay clock's demo-moment presets.

Where this sits in the flow:
    docs/04_demo_storyline.md (hand-curated moments) -> [this module] ->
    nih.api.routers.clock (`GET /api/clock`) -> the portal's replay-clock
    picker (M7).

What it does:
    `DEMO_MOMENTS` is a fixed, hand-written list of named `as_of` presets for
    the demo -- never derived from `qih_telecom_synthetic_v1/eval/` (CLAUDE.md
    hard rule 2: only `tests/eval/` harness code may read that answer key).
    Each entry's `as_of`/description come straight from the public planning
    docs (`docs/01_plan.md`, `docs/04_demo_storyline.md`), not the ground-truth
    incident table.

Key domain notes:
    - The primary scenario moment's timestamp matches `Settings.replay_default_as_of`
      exactly (both sourced from the same plan doc) -- kept as two values
      rather than one import so `Settings` has no dependency on `nih.replay`.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class DemoMoment(BaseModel):
    """One named, pre-scripted replay-clock preset shown in the portal's clock picker."""

    key: str
    label: str
    as_of: datetime
    description: str
    question: str | None = None


# Hand-curated from docs/04_demo_storyline.md's storyline table -- every
# timestamp is a replay moment the demo script already walks through, not a
# value read from the eval answer key.
DEMO_MOMENTS: tuple[DemoMoment, ...] = (
    DemoMoment(
        key="pre-upgrade-baseline",
        label="17 Oct 21:00 — Baseline: venue event, network healthy",
        as_of=datetime(2026, 10, 17, 21, 0),
        description=(
            "Expected event-load evening at the same venue, before the CSR-OS 7.5.0 "
            "rollout -- R3 and R4 behave the same at comparable load. A negative control."
        ),
    ),
    DemoMoment(
        key="early-signal",
        label="28 Oct 21:30 — Early warning: precursor on Riverside East",
        as_of=datetime(2026, 10, 28, 21, 30),
        description=(
            "A weak, pre-incident signal on the 7.5.0-upgraded routers, well before "
            "the sell-out concert -- proactive detection, not reactive."
        ),
    ),
    DemoMoment(
        key="concert-onset",
        label="30 Oct 18:30 — Event start: degradation begins",
        as_of=datetime(2026, 10, 30, 18, 30),
        description="KPI cards turn amber as drop rate and transport loss start rising.",
    ),
    DemoMoment(
        key="concert-night",
        label="30 Oct 19:15 — Incident under investigation: Riverside East",
        as_of=datetime(2026, 10, 30, 19, 15),
        description=(
            "The full Riverside cluster degradation: root cause, evidence, dismissed "
            "alternatives, and the action arbiter's recommendation."
        ),
    ),
    DemoMoment(
        key="steering-decision",
        label="30 Oct 21:15 — Remediation decision: traffic steering",
        as_of=datetime(2026, 10, 30, 21, 15),
        description=(
            "The action arbiter rejects the 'obvious' traffic-steering fix -- the "
            "candidate neighbour cells share the same defective ring -- and recommends "
            "a rollback or QoS workaround instead, pending transport engineer sign-off."
        ),
        question="Should we apply traffic steering from the most degraded Riverside site?",
    ),
)


def get_default_as_of(replay_default_as_of: str) -> datetime:
    """Parse `Settings.replay_default_as_of` into a `datetime`.

    Args:
        replay_default_as_of: ISO-8601 local-time string from `Settings`.

    Returns:
        The parsed default replay clock.
    """
    return datetime.fromisoformat(replay_default_as_of)
