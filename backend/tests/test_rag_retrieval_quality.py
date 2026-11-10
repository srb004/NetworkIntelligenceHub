"""Retrieval-quality integration tests: real embeddings against the real index.

Where this sits in the flow:
    data/kb/kb_chunks.parquet (built via `just build-kb`, real Azure OpenAI
    embeddings) -> nih.rag.retriever -> this test, scored against the
    labelled query set in backend/tests/data/kb_queries.yaml.

What it does:
    For each labelled query, retrieves the top 5 chunks and checks the
    expected doc_id lands within the labelled rank (or, for the time-safety
    case, is not returned at all), then reports hit@1/3/5 across the
    rank-based queries -- the numbers quoted in the M4 checkpoint.

Key domain notes:
    - Skipped (not failed) if data/kb/kb_chunks.parquet doesn't exist yet
      (run `just build-kb` first) or no embedder/API key is configured --
      mirrors test_primary_scenario_leakage_integration.py's skip-if-unreachable pattern.
"""

from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path
from typing import cast

import pandas as pd
import pytest
import yaml

from nih.config.constants import KB_CHUNKS_FILENAME
from nih.config.settings import get_settings
from nih.llm.factory import Embedder, get_embedder
from nih.rag.retriever import RetrievalHit, retrieve

pytestmark = pytest.mark.integration

logger = logging.getLogger(__name__)

_QUERIES_PATH = Path(__file__).resolve().parent / "data" / "kb_queries.yaml"
_MAX_K = 5


def _load_queries() -> list[dict[str, object]]:
    return cast(
        "list[dict[str, object]]", yaml.safe_load(_QUERIES_PATH.read_text(encoding="utf-8"))
    )


def _first_rank_of_doc(hits: list[RetrievalHit], doc_id: str) -> int | None:
    """1-based rank of the first hit matching `doc_id`, or `None` if absent."""
    for rank, hit in enumerate(hits, start=1):
        if hit.doc_id == doc_id:
            return rank
    return None


@pytest.fixture(scope="module")
def chunks_df() -> pd.DataFrame:
    settings = get_settings()
    path = Path(settings.kb_index_dir) / KB_CHUNKS_FILENAME
    if not path.exists():
        pytest.skip(f"{path} not found -- run `just build-kb` first")
    return pd.read_parquet(path, engine="pyarrow")


@pytest.fixture(scope="module")
def embedder(chunks_df: pd.DataFrame) -> Embedder:
    if not chunks_df["embedding"].notna().any():
        pytest.skip("index has no embeddings (BM25-only build) -- rebuild with an API key")
    try:
        return get_embedder(get_settings())
    except Exception as exc:  # noqa: BLE001 - treat as "not configured", not a failure
        pytest.skip(f"no embedder available: {exc}")
        raise


def test_primary_scenario_query_and_the_rest_of_the_labelled_set(
    chunks_df: pd.DataFrame, embedder: Embedder
) -> None:
    """Runs every labelled query, asserts its expectation, and reports hit@1/3/5."""
    queries = _load_queries()
    rank_queries = [q for q in queries if not q.get("not_returned")]
    hits_at = {1: 0, 3: 0, 5: 0}

    for case in queries:
        result = retrieve(
            str(case["query"]),
            as_of=datetime.fromisoformat(str(case["as_of"])),
            chunks_df=chunks_df,
            embedder=embedder,
            k=_MAX_K,
        )
        rank = _first_rank_of_doc(result.hits, str(case["expect_doc_id"]))

        if case.get("not_returned"):
            assert rank is None, (
                f"{case['name']}: {case['expect_doc_id']} must not be returned "
                f"at as_of={case['as_of']}, but ranked {rank}"
            )
            continue

        within_top_k = int(case["within_top_k"])  # type: ignore[call-overload]
        assert rank is not None and rank <= within_top_k, (
            f"{case['name']}: expected {case['expect_doc_id']} within top "
            f"{within_top_k}, got rank {rank}"
        )
        for k in hits_at:
            if rank is not None and rank <= k:
                hits_at[k] += 1

    total = len(rank_queries)
    report = {k: f"{v}/{total} ({v / total:.0%})" for k, v in hits_at.items()}
    logger.info("knowledge-vault retrieval quality: hit@1=%s hit@3=%s hit@5=%s", *report.values())
    print(f"\nhit@1={report[1]}  hit@3={report[3]}  hit@5={report[5]}")
