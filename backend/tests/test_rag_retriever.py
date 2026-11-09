"""Tests for nih.rag.retriever (fake chunks/embedder; no network).

Where this sits in the flow:
    Verifies BM25 exact-id matching, RRF fusion order, as_of visibility, and
    the BM25-only fallback in isolation, independent of a real parquet index
    or a real embedding provider.
"""

from __future__ import annotations

from datetime import date, datetime

import numpy as np
import pandas as pd

from nih.rag.retriever import (
    bm25_scores,
    embedding_scores,
    reciprocal_rank_fusion,
    retrieve,
    tokenize,
)


def _chunks_df(rows: list[dict[str, object]]) -> pd.DataFrame:
    return pd.DataFrame(rows)


def _row(
    chunk_id: str,
    doc_id: str,
    text: str,
    doc_date_: date,
    embedding: list[float] | None = None,
    doc_type: str = "Release notes",
) -> dict[str, object]:
    return {
        "chunk_id": chunk_id,
        "doc_id": doc_id,
        "title": f"Title {doc_id}",
        "doc_type": doc_type,
        "owner": "Vendor X",
        "doc_date": doc_date_,
        "section_path": "Known issues",
        "text": text,
        "embedding": embedding,
    }


class _FakeEmbedder:
    """Deterministic fake: embeds by presence of a few marker tokens."""

    def __init__(self, query_vector: list[float]) -> None:
        self._query_vector = query_vector

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._query_vector for _ in texts]


# --- tokenizer / BM25 ----------------------------------------------------------


def test_tokenize_keeps_hyphenated_and_dotted_ids_as_single_tokens() -> None:
    tokens = tokenize("Apply SB-HIGHLOAD on CSR-OS 7.5.0, see KI-7712.")
    assert "sb-highload" in tokens
    assert "ki-7712" in tokens
    assert "7.5.0" in tokens


def test_bm25_finds_the_exact_id_match() -> None:
    """A chunk containing the queried id scores strictly higher than distractors."""
    texts = [
        "Under SB-DEFAULT, utilisation above 65% can exhaust the buffer for KI-7712.",
        "Unrelated cosmetic issue about fan tray LEDs, nothing to do with buffers.",
        "Segment-routing TE for access rings, TI-LFA with node protection.",
    ]
    scores = bm25_scores("KI-7712 buffer exhaustion", texts)

    assert scores[0] > scores[1]
    assert scores[0] > scores[2]


def test_bm25_empty_query_or_texts_returns_zeros() -> None:
    assert bm25_scores("", ["some text"]) == [0.0]
    assert bm25_scores("query", []) == []


# --- embedding cosine similarity -------------------------------------------------


def test_embedding_scores_ranks_the_closest_vector_first() -> None:
    query = [1.0, 0.0]
    matrix = np.array([[1.0, 0.0], [0.0, 1.0], [0.7, 0.7]])

    scores = embedding_scores(query, matrix)

    assert scores[0] > scores[2] > scores[1]


def test_embedding_scores_handles_zero_norm_rows_and_query() -> None:
    matrix = np.array([[0.0, 0.0], [1.0, 0.0]])
    assert embedding_scores([1.0, 0.0], matrix) == [0.0, 1.0]
    assert embedding_scores([0.0, 0.0], matrix) == [0.0, 0.0]


# --- reciprocal rank fusion ------------------------------------------------------


def test_rrf_fusion_prefers_items_ranked_well_in_both_lists() -> None:
    """Item 2 is #1 in one ranking and #2 in the other -- it should fuse to the top."""
    ranking_a = [2, 0, 1]
    ranking_b = [0, 2, 1]

    fused = reciprocal_rank_fusion([ranking_a, ranking_b], rrf_k=60)

    assert [idx for idx, _ in fused] == [2, 0, 1]


def test_rrf_fusion_single_ranking_preserves_order() -> None:
    fused = reciprocal_rank_fusion([[3, 1, 2]], rrf_k=60)
    assert [idx for idx, _ in fused] == [3, 1, 2]


# --- retrieve(): as_of gating + BM25-only fallback -------------------------------


def test_retrieve_hides_a_chunk_from_a_future_dated_document() -> None:
    chunks = _chunks_df(
        [
            _row(
                "KV-001::005", "KV-001", "buffer exhaustion KI-7712 SB-HIGHLOAD", date(2026, 10, 19)
            ),
            _row(
                "KV-999::000",
                "KV-999",
                "buffer exhaustion KI-7712 but from the future",
                date(2026, 11, 1),
            ),
        ]
    )

    result = retrieve(
        "KI-7712 buffer exhaustion",
        as_of=datetime(2026, 10, 18, 19, 15),
        chunks_df=chunks,
        embedder=None,
        k=5,
    )

    doc_ids = [hit.doc_id for hit in result.hits]
    assert "KV-001" not in doc_ids
    assert "KV-999" not in doc_ids
    assert result.hits == []
    assert any("no knowledge-vault chunks visible" in w for w in result.warnings)


def test_retrieve_bm25_only_fallback_with_no_embedder() -> None:
    chunks = _chunks_df(
        [
            _row(
                "KV-001::005", "KV-001", "buffer exhaustion KI-7712 SB-HIGHLOAD", date(2026, 10, 19)
            ),
            _row("KV-002::000", "KV-002", "upgrade procedure unrelated text", date(2026, 9, 18)),
        ]
    )

    result = retrieve(
        "KI-7712 buffer exhaustion",
        as_of=datetime(2026, 10, 30, 19, 15),
        chunks_df=chunks,
        embedder=None,
        k=5,
    )

    assert result.hits[0].doc_id == "KV-001"
    assert any("no embedder configured" in w for w in result.warnings)


def test_retrieve_bm25_only_fallback_when_embeddings_column_missing() -> None:
    chunks = _chunks_df(
        [
            _row(
                "KV-001::005",
                "KV-001",
                "buffer exhaustion KI-7712",
                date(2026, 10, 19),
                embedding=None,
            ),
            _row("KV-002::000", "KV-002", "upgrade procedure", date(2026, 9, 18), embedding=None),
        ]
    )

    result = retrieve(
        "KI-7712",
        as_of=datetime(2026, 10, 30, 19, 15),
        chunks_df=chunks,
        embedder=_FakeEmbedder([1.0, 0.0]),
        k=5,
    )

    assert any("no embeddings available" in w for w in result.warnings)
    assert result.hits[0].doc_id == "KV-001"


def test_retrieve_uses_embeddings_when_available_and_no_warning_is_raised() -> None:
    chunks = _chunks_df(
        [
            _row(
                "KV-001::005",
                "KV-001",
                "buffer exhaustion KI-7712",
                date(2026, 10, 19),
                embedding=[1.0, 0.0],
            ),
            _row(
                "KV-002::000",
                "KV-002",
                "upgrade procedure",
                date(2026, 9, 18),
                embedding=[0.0, 1.0],
            ),
        ]
    )

    result = retrieve(
        "KI-7712",
        as_of=datetime(2026, 10, 30, 19, 15),
        chunks_df=chunks,
        embedder=_FakeEmbedder([1.0, 0.0]),
        k=5,
    )

    assert result.warnings == []
    assert result.hits[0].doc_id == "KV-001"


def test_retrieve_doc_types_filter() -> None:
    chunks = _chunks_df(
        [
            _row(
                "KV-001::005",
                "KV-001",
                "buffer exhaustion KI-7712",
                date(2026, 10, 19),
                doc_type="Release notes",
            ),
            _row(
                "KV-003::000",
                "KV-003",
                "roll back CSR software KI-7712 reference",
                date(2026, 5, 2),
                doc_type="Procedure",
            ),
        ]
    )

    result = retrieve(
        "KI-7712",
        as_of=datetime(2026, 10, 30, 19, 15),
        chunks_df=chunks,
        embedder=None,
        k=5,
        doc_types=["Procedure"],
    )

    assert [hit.doc_id for hit in result.hits] == ["KV-003"]


def test_retrieve_bm25_only_when_query_embedding_raises() -> None:
    class _BrokenEmbedder:
        def embed(self, texts: list[str]) -> list[list[float]]:
            raise RuntimeError("network down")

    chunks = _chunks_df(
        [
            _row(
                "KV-001::005",
                "KV-001",
                "buffer exhaustion KI-7712",
                date(2026, 10, 19),
                embedding=[1.0, 0.0],
            ),
        ]
    )

    result = retrieve(
        "KI-7712",
        as_of=datetime(2026, 10, 30, 19, 15),
        chunks_df=chunks,
        embedder=_BrokenEmbedder(),
        k=5,
    )

    assert result.hits[0].doc_id == "KV-001"
    assert any("embedding lookup failed" in w for w in result.warnings)
