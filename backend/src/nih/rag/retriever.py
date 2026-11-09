"""Hybrid (BM25 + embedding) retrieval over the knowledge vault index.

Where this sits in the flow:
    data/kb/kb_chunks.parquet (scripts/build_kb_index.py's output) ->
    [this module] -> nih.tools.knowledge (search_knowledge/get_document).

What it does:
    `retrieve` applies the `as_of` visibility gate (nih.tools.asof.kb_doc_visible),
    scores every visible chunk with BM25 (exact-id matches: "KI-7712",
    "CSR-OS 7.5.0", "SB-HIGHLOAD") and, when embeddings are available and the
    embedding call succeeds, cosine similarity -- then fuses the two rankings
    with reciprocal rank fusion (RRF). Pure Python/numpy over an in-memory
    DataFrame; no vector database at this corpus size (~1.5k words). See
    docs/adr/0002-rag-design.md for the scale-up path (Databricks Vector Search).

Key domain notes:
    - If no embedder is configured, the index has no embeddings (offline
      build), or the live embedding call fails (no network/key), retrieval
      silently falls back to BM25-only and reports why in `warnings` -- the
      offline demo must still work.
    - The BM25 tokenizer keeps hyphenated/dotted ids as single tokens
      ("ki-7712", "7.5.0", "sb-highload"), since exact-id matches are what
      this corpus's retrieval quality hinges on (M4 task spec).
    - BM25 scores `nih.rag.chunker.chunk_search_text` (title + section_path +
      body), not the bare body text, for the same reason the embedder is
      built on it too -- see that function's docstring.
"""

from __future__ import annotations

import logging
import math
import re
from collections import Counter
from datetime import date, datetime
from typing import cast

import numpy as np
import pandas as pd
from pydantic import BaseModel, Field

from nih.config.constants import BM25_B, BM25_K1, KB_DEFAULT_TOP_K, RRF_K
from nih.llm.factory import Embedder
from nih.rag.chunker import chunk_search_text
from nih.tools.asof import kb_doc_visible

logger = logging.getLogger(__name__)

# A run of alnum, optionally joined by single '.'/'-' separators that are each
# followed by more alnum -- so "ki-7712" and "7.5.0" survive as one token each,
# but trailing sentence punctuation ("KI-7712.") is not swept into the token.
_TOKEN_RE = re.compile(r"[a-z0-9]+(?:[.\-][a-z0-9]+)*")


class RetrievalHit(BaseModel):
    """One scored, cited knowledge-vault chunk."""

    chunk_id: str
    doc_id: str
    title: str
    doc_type: str
    owner: str
    doc_date: date
    section_path: str
    text: str
    score: float


class RetrievalResult(BaseModel):
    """`retrieve`'s return value: ranked hits plus any fallback warnings."""

    hits: list[RetrievalHit] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def tokenize(text: str) -> list[str]:
    """Lowercase tokenizer that keeps hyphenated/dotted ids as single tokens.

    "KI-7712", "SB-HIGHLOAD" and "7.5.0" must each survive as one token, since
    exact-id matches are what BM25 needs to catch in this corpus.
    """
    return _TOKEN_RE.findall(text.lower())


def bm25_scores(query: str, texts: list[str]) -> list[float]:
    """Score every text in `texts` against `query` with BM25 (Okapi, +1 idf).

    Args:
        query: Free-text search query.
        texts: Candidate chunk texts, in the order to score.

    Returns:
        One BM25 score per text, same order as `texts` (0.0 for an empty
        `texts` list or a query with no tokens).
    """
    query_terms = tokenize(query)
    if not texts or not query_terms:
        return [0.0] * len(texts)

    doc_tokens = [tokenize(t) for t in texts]
    doc_lengths = [len(toks) for toks in doc_tokens]
    avg_doc_length = sum(doc_lengths) / len(doc_lengths)
    n_docs = len(texts)

    doc_freq: Counter[str] = Counter()
    for toks in doc_tokens:
        doc_freq.update(set(toks))

    idf = {
        term: math.log(1 + (n_docs - doc_freq[term] + 0.5) / (doc_freq[term] + 0.5))
        for term in set(query_terms)
    }

    scores: list[float] = []
    for toks, length in zip(doc_tokens, doc_lengths, strict=True):
        term_counts = Counter(toks)
        score = 0.0
        norm_length = length / avg_doc_length if avg_doc_length else 1.0
        for term in query_terms:
            freq = term_counts.get(term, 0)
            if freq == 0:
                continue
            denom = freq + BM25_K1 * (1 - BM25_B + BM25_B * norm_length)
            score += idf[term] * (freq * (BM25_K1 + 1)) / denom
        scores.append(score)
    return scores


def embedding_scores(query_vector: list[float], embedding_matrix: np.ndarray) -> list[float]:
    """Cosine similarity between `query_vector` and each row of `embedding_matrix`.

    Args:
        query_vector: The query's embedding.
        embedding_matrix: One embedding per row, same order as the candidates.

    Returns:
        One cosine similarity per row (0.0 for a zero-norm query or an empty matrix).
    """
    if embedding_matrix.size == 0:
        return []
    query = np.asarray(query_vector, dtype=float)
    query_norm = np.linalg.norm(query)
    if query_norm == 0:
        return [0.0] * len(embedding_matrix)

    doc_norms = np.linalg.norm(embedding_matrix, axis=1)
    safe_norms = np.where(doc_norms == 0, 1.0, doc_norms)
    similarities = (embedding_matrix @ query) / (safe_norms * query_norm)
    return cast("list[float]", np.where(doc_norms == 0, 0.0, similarities).tolist())


def reciprocal_rank_fusion(
    rankings: list[list[int]], rrf_k: int = RRF_K
) -> list[tuple[int, float]]:
    """Fuse one or more best-first rankings of the same item indices via RRF.

    Args:
        rankings: One or more rankings, each a list of item indices ordered
            best (rank 1) first.
        rrf_k: Rank-offset constant (see constants.RRF_K).

    Returns:
        (index, fused_score) pairs sorted by fused score descending.
    """
    fused: dict[int, float] = {}
    for ranking in rankings:
        for rank, idx in enumerate(ranking, start=1):
            fused[idx] = fused.get(idx, 0.0) + 1.0 / (rrf_k + rank)
    return sorted(fused.items(), key=lambda pair: pair[1], reverse=True)


def retrieve(
    query: str,
    as_of: datetime,
    chunks_df: pd.DataFrame,
    embedder: Embedder | None,
    k: int = KB_DEFAULT_TOP_K,
    doc_types: list[str] | None = None,
) -> RetrievalResult:
    """Hybrid-search `chunks_df` for `query`, respecting `as_of` visibility.

    Args:
        query: Free-text search query.
        as_of: Replay clock; a chunk whose document postdates this is never
            returned (`nih.tools.asof.kb_doc_visible`).
        chunks_df: The knowledge-vault chunk table (as written by
            scripts/build_kb_index.py), with at least `chunk_id`, `doc_id`,
            `title`, `doc_type`, `owner`, `doc_date`, `section_path`, `text`,
            and an optional `embedding` column (one vector per row, or `None`
            for a BM25-only-built index).
        embedder: Used to embed `query` for the embedding-similarity ranking.
            `None` forces BM25-only.
        k: Number of hits to return.
        doc_types: Restrict to these `doc_type` values, if given.

    Returns:
        A `RetrievalResult` with up to `k` hits (RRF-fused order) and any
        BM25-only-fallback `warnings`.
    """
    warnings: list[str] = []

    visible_mask = chunks_df["doc_date"].map(lambda d: kb_doc_visible(d, as_of))
    visible = chunks_df[visible_mask]
    if doc_types:
        visible = visible[visible["doc_type"].isin(doc_types)]
    visible = visible.reset_index(drop=True)

    if visible.empty:
        return RetrievalResult(
            hits=[], warnings=["no knowledge-vault chunks visible at this as_of"]
        )

    texts = visible["text"].tolist()
    search_texts = [
        chunk_search_text(title, section_path, text)
        for title, section_path, text in zip(
            visible["title"], visible["section_path"], texts, strict=True
        )
    ]
    bm25 = bm25_scores(query, search_texts)
    rankings = [sorted(range(len(texts)), key=lambda i: bm25[i], reverse=True)]

    has_embeddings = "embedding" in visible.columns and bool(visible["embedding"].notna().all())
    if embedder is None:
        warnings.append("BM25-only: no embedder configured")
    elif not has_embeddings:
        warnings.append("BM25-only: no embeddings available in the index")
    else:
        try:
            query_vector = embedder.embed([query])[0]
            embedding_matrix = np.array(visible["embedding"].tolist(), dtype=float)
            embed_scores = embedding_scores(query_vector, embedding_matrix)
            rankings.append(sorted(range(len(texts)), key=lambda i: embed_scores[i], reverse=True))
        except Exception as exc:  # noqa: BLE001 - offline/no-key fallback must not raise
            logger.warning("embedding retrieval failed, falling back to BM25-only", exc_info=exc)
            warnings.append(f"BM25-only: embedding lookup failed ({type(exc).__name__}: {exc})")

    fused = reciprocal_rank_fusion(rankings)
    hits = [
        RetrievalHit(
            chunk_id=str(visible.at[idx, "chunk_id"]),
            doc_id=str(visible.at[idx, "doc_id"]),
            title=str(visible.at[idx, "title"]),
            doc_type=str(visible.at[idx, "doc_type"]),
            owner=str(visible.at[idx, "owner"]),
            doc_date=cast("date", visible.at[idx, "doc_date"]),
            section_path=str(visible.at[idx, "section_path"]),
            text=str(visible.at[idx, "text"]),
            score=score,
        )
        for idx, score in fused[:k]
    ]
    return RetrievalResult(hits=hits, warnings=warnings)
