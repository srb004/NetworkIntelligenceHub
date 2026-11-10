"""Shared keyword matcher for the 3 generic red-herring categories (M5-B).

Where this sits in the flow:
    hypothesis_ranker's dismissed-alternative text / report_writer's
    red_herrings section -> [this module] <- tests/eval/run_eval.py and
    backend/tests/test_primary_scenario_rca_integration.py (both score red-herring
    coverage against the same categories, so the matching logic lives once).

What it does:
    Maps free text to zero or more of three domain-generic categories --
    weather, power, capacity -- by keyword. These are the three families of
    external/precursor signal the task brief calls out as commonly-seen red
    herrings across incidents generally; no incident-specific wording lives
    here.
"""

from __future__ import annotations

RED_HERRING_KEYWORDS: dict[str, tuple[str, ...]] = {
    "weather": ("storm", "weather", "thunderstorm", "wind"),
    "power": ("mains", "power", "battery"),
    "capacity": ("prb", "capacity", "congestion", "load"),
}


def red_herring_categories(text: str) -> set[str]:
    """Map free text to the generic red-herring categories it mentions.

    Args:
        text: Free text to scan, e.g. a dismissed hypothesis's
            `l3_failure_mode` + `dismissed_reason`, or a ground-truth
            `red_herrings` cell.

    Returns:
        The subset of `RED_HERRING_KEYWORDS`' keys whose keywords appear
        (case-insensitive) in `text`.
    """
    lowered = text.lower()
    return {
        category
        for category, keywords in RED_HERRING_KEYWORDS.items()
        if any(keyword in lowered for keyword in keywords)
    }
