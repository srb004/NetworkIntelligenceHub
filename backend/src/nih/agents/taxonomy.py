"""Shared taxonomy-table loader for the supervisor and hypothesis ranker.

Where this sits in the flow:
    nih_reference.taxonomy (Unity Catalog / DuckDB) -> [this module] ->
    nih.agents.nodes.{supervisor,hypothesis_ranker} (prompt context + the
    deterministic `l3_failure_mode -> routed_to_agent` correction map).

What it does:
    Loads the full taxonomy reference table (static, no `as_of` filter -- it
    never changes during a replay) and renders it as markdown for an LLM
    prompt's context, so both nodes that need it don't duplicate the query.
"""

from __future__ import annotations

import pandas as pd

from nih.data.factory import get_backend


def load_taxonomy() -> pd.DataFrame:
    """Load the full `taxonomy` reference table.

    Returns:
        One row per taxonomy entry, columns `l1_domain, l2_subdomain,
        l3_failure_mode, description, routed_to_agent`.
    """
    backend = get_backend()
    return backend.query(
        "SELECT l1_domain, l2_subdomain, l3_failure_mode, description, routed_to_agent "
        f"FROM {backend.table('taxonomy')}"
    )


def taxonomy_markdown(taxonomy: pd.DataFrame) -> str:
    """Render the taxonomy table as markdown, for an LLM prompt's context.

    Args:
        taxonomy: The table returned by `load_taxonomy`.

    Returns:
        A markdown table with columns l1_domain, l2_subdomain,
        l3_failure_mode, routed_to_agent.
    """
    header = "| l1_domain | l2_subdomain | l3_failure_mode | routed_to_agent |"
    sep = "|---|---|---|---|"
    rows = [
        f"| {row.l1_domain} | {row.l2_subdomain} | {row.l3_failure_mode} | {row.routed_to_agent} |"
        for row in taxonomy.itertuples()
    ]
    return "\n".join([header, sep, *rows])
