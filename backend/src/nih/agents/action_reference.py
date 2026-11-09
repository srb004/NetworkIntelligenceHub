"""Shared action-catalog loader for the supervisor (M5-B "should we do X?" questions).

Where this sits in the flow:
    nih_reference.action_catalog (Unity Catalog / DuckDB) -> [this module] ->
    nih.agents.nodes.supervisor (prompt context for extracting a question's
    `proposed_action_id`, if any).

What it does:
    Loads the full action-catalog reference table (static, no `as_of` filter)
    and renders it as markdown for an LLM prompt's context -- mirrors
    `nih.agents.taxonomy`'s `load_taxonomy`/`taxonomy_markdown` pattern exactly,
    kept as its own small module rather than folded into `taxonomy.py` since
    the two reference tables are unrelated and each loader is one page long.

Key domain notes:
    - This is read-only reference data (`reference/action_catalog.csv`), not
      the answer key -- distinct from `qih_telecom_synthetic_v1/eval/`, which
      no agent code may ever read.
    - Action *eligibility* stays fully deterministic
      (`nih.tools.actions.check_action`/`rank_actions`); this loader only
      helps the supervisor name which catalogued action a question is asking
      about, a classification task, not an eligibility decision.
"""

from __future__ import annotations

import pandas as pd

from nih.data.factory import get_backend

_ACTION_CATALOG_COLUMNS = (
    "action_id, action_name, domain, risk_tier, approval_required, preconditions"
)


def load_action_catalog() -> pd.DataFrame:
    """Load the full `action_catalog` reference table.

    Returns:
        One row per catalogued action, columns `action_id, action_name,
        domain, risk_tier, approval_required, preconditions`.
    """
    backend = get_backend()
    return backend.query(f"SELECT {_ACTION_CATALOG_COLUMNS} FROM {backend.table('action_catalog')}")


def action_catalog_markdown(action_catalog: pd.DataFrame) -> str:
    """Render the action catalog as markdown, for an LLM prompt's context.

    Args:
        action_catalog: The table returned by `load_action_catalog`.

    Returns:
        A markdown table with columns action_id, action_name, domain,
        preconditions (risk_tier/approval_required omitted from the
        rendering -- not needed to identify *which* action a question means,
        only its name/preconditions).
    """
    header = "| action_id | action_name | domain | preconditions |"
    sep = "|---|---|---|---|"
    rows = [
        f"| {row.action_id} | {row.action_name} | {row.domain} | {row.preconditions} |"
        for row in action_catalog.itertuples()
    ]
    return "\n".join([header, sep, *rows])
