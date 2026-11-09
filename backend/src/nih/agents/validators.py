"""The citation validator: no LLM claim survives without a real evidence_id.

Where this sits in the flow:
    nih.agents.nodes.{hypothesis_ranker,report_writer} -> [this module] ->
    `InvestigationState.hypotheses` / `RCAReport` (only cited claims remain).

What it does:
    Filters a `Finding`/`Hypothesis`'s evidence_ids down to the ones that
    actually exist in the run's `state.evidence` store, and drops a claim
    outright if none of its cited ids resolve.

Key domain notes:
    - Action-eligibility objects (`ActionAssessment`, `RecommendedAction`,
      `RejectedAction`) are deliberately NOT run through this validator: they
      are deterministic code output (`nih.tools.actions.rank_actions`), not an
      LLM assertion, and `PreconditionCheck.evidence_id`s do not resolve
      against `state.evidence` by construction (the underlying `Evidence`
      objects `check_action` computes internally are discarded, only the id
      string is kept) -- see docs/03_milestones.md's M5-A entry.
    - A *partial* match is kept (trimmed to the valid subset) rather than
      dropped outright: a claim citing one real and one typo'd/hallucinated
      id is still a claim worth keeping, just not fully as asserted.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import TypeVar

from nih.agents.state import Finding, Hypothesis
from nih.tools.evidence import Evidence

logger = logging.getLogger(__name__)

# The only two claim shapes this validator runs against -- both carry a
# plain `evidence_ids: list[str]` field and support `model_copy(update=...)`.
Citing = TypeVar("Citing", Finding, Hypothesis)


def validate_citations(evidence_ids: Sequence[str], known: dict[str, Evidence]) -> list[str]:
    """Filter `evidence_ids` down to the ones that exist in `known`.

    Args:
        evidence_ids: Evidence ids an LLM claim cited.
        known: The run's evidence store (`InvestigationState.evidence`).

    Returns:
        The subset of `evidence_ids` present in `known`, order preserved.
    """
    return [eid for eid in evidence_ids if eid in known]


def _item_evidence_ids(item: Finding | Hypothesis) -> list[str]:
    """Return `item`'s cited evidence_ids, whichever of the two field names it uses."""
    if isinstance(item, Finding):
        return item.evidence_ids
    return item.supporting_evidence_ids + item.contradicting_evidence_ids


def drop_uncited_claims(items: Sequence[Citing], known: dict[str, Evidence]) -> list[Citing]:
    """Trim each item's evidence_ids to known ids; drop items left with none.

    Step 1: for each item, filter its cited evidence_ids to those that
        resolve against `known` (`Finding.evidence_ids`, or
        `Hypothesis.supporting_evidence_ids` + `contradicting_evidence_ids`).
    Step 2: an item with zero surviving ids made a claim backed by nothing
        real -- drop it entirely, with a warning log naming the claim.
    Step 3: an item with a partial match is kept, trimmed to only the valid
        ids -- it's still evidence-backed, just not as fully as claimed.

    Args:
        items: `Finding`s or `Hypothesis`es to validate (not mixed -- callers
            validate one kind at a time).
        known: The run's evidence store (`InvestigationState.evidence`).

    Returns:
        A new list, same order, with uncited items removed and partially-
        cited items trimmed.
    """
    kept: list[Citing] = []
    for item in items:
        cited = _item_evidence_ids(item)
        valid_ids = set(validate_citations(cited, known))
        if not valid_ids:
            logger.warning("dropping uncited claim", extra={"claim": _claim_text(item)})
            continue
        if len(valid_ids) != len(cited):
            dropped = sorted(set(cited) - valid_ids)
            logger.info("trimming partially-cited claim", extra={"dropped_evidence_ids": dropped})
            item = _trim(item, valid_ids)
        kept.append(item)
    return kept


def _claim_text(item: Finding | Hypothesis) -> str:
    """A short human-readable label for a dropped-claim log line."""
    return item.claim if isinstance(item, Finding) else item.narrative


def _trim(item: Citing, valid_ids: set[str]) -> Citing:
    """Rebuild `item` with its evidence_ids fields filtered to `valid_ids`."""
    if isinstance(item, Finding):
        return item.model_copy(
            update={"evidence_ids": [eid for eid in item.evidence_ids if eid in valid_ids]}
        )
    return item.model_copy(
        update={
            "supporting_evidence_ids": [
                eid for eid in item.supporting_evidence_ids if eid in valid_ids
            ],
            "contradicting_evidence_ids": [
                eid for eid in item.contradicting_evidence_ids if eid in valid_ids
            ],
        }
    )
