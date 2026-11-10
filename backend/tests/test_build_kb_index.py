"""Tests for scripts/build_kb_index.py (unit, no network/Databricks).

Where this sits in the flow:
    Verifies the chunk-collection, embedding-cache-reuse, and batch-failure-
    tolerance logic against the real read-only knowledge vault and fake
    embedders -- the Delta write itself is exercised for real via `just
    build-kb`, not unit-tested here.
"""

from __future__ import annotations

from build_kb_index import (
    _DEFAULT_VAULT_DIRS,
    build_all_chunks,
    embed_chunks,
)

from nih.rag.chunker import chunk_search_text

# These tests check `build_all_chunks` against the real, read-only 12-doc
# vault specifically (not `knowledge_extra/`'s 8 docs too) --
# `_DEFAULT_VAULT_DIRS[0]` is always the `qih_telecom_synthetic_v1/knowledge_vault` entry.
_VAULT_DIR = [_DEFAULT_VAULT_DIRS[0]]


def test_build_all_chunks_reads_the_real_vault() -> None:
    """Every one of the 12 real KV-*.md documents yields at least one chunk."""
    chunks = build_all_chunks(_VAULT_DIR)

    doc_ids = {c.doc_id for c in chunks}
    assert doc_ids == {f"KV-{i:03d}" for i in range(1, 13)}
    ki_7712 = next(c for c in chunks if c.doc_id == "KV-001" and "KI-7712" in c.section_path)
    assert "SB-HIGHLOAD" in ki_7712.text


def test_embed_chunks_with_no_embedder_returns_all_none_and_warns() -> None:
    chunks = build_all_chunks(_VAULT_DIR)[:3]

    embeddings, warnings = embed_chunks(chunks, embedder=None, cache={})

    assert embeddings == [None] * len(chunks)
    assert any("no embedder configured" in w for w in warnings)


class _FakeEmbedder:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(texts)
        return [[float(len(t)), 0.0] for t in texts]


def test_embed_chunks_reuses_cache_and_only_embeds_new_chunks() -> None:
    chunks = build_all_chunks(_VAULT_DIR)[:3]
    cached_hash = chunks[0].content_hash
    cache = {cached_hash: [9.9, 9.9]}
    embedder = _FakeEmbedder()

    embeddings, warnings = embed_chunks(chunks, embedder, cache)

    assert embeddings[0] == [9.9, 9.9]  # reused from cache, not re-embedded
    assert all(e is not None for e in embeddings)
    assert warnings == []
    embedded_texts = {text for batch in embedder.calls for text in batch}
    cached_search_text = chunk_search_text(chunks[0].title, chunks[0].section_path, chunks[0].text)
    other_search_text = chunk_search_text(chunks[1].title, chunks[1].section_path, chunks[1].text)
    assert cached_search_text not in embedded_texts
    assert other_search_text in embedded_texts


def test_embed_chunks_tolerates_a_failing_batch() -> None:
    chunks = build_all_chunks(_VAULT_DIR)[:2]

    class _BrokenEmbedder:
        def embed(self, texts: list[str]) -> list[list[float]]:
            raise RuntimeError("network down")

    embeddings, warnings = embed_chunks(chunks, _BrokenEmbedder(), cache={})

    assert embeddings == [None, None]
    assert any("embedding batch" in w and "failed" in w for w in warnings)
