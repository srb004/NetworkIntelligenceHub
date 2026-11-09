"""Loads the knowledge-vault chunk index (parquet) + an embedder.

Where this sits in the flow:
    data/kb/kb_chunks.parquet (scripts/build_kb_index.py's output) ->
    [this module] -> nih.tools.knowledge (search_knowledge/get_document).

What it does:
    `get_knowledge_index()` mirrors nih.data.factory.get_backend(): a
    process-wide cached singleton built from `get_settings()`, or a fresh,
    unshared `KnowledgeIndex` when explicit `settings` are passed (what tests
    use to inject a tiny fake chunk table with no real parquet file).

Key domain notes:
    - If no embedder can be built (no API key, no network), the index still
      loads -- `embedder` is `None` and nih.rag.retriever falls back to
      BM25-only, with a warning, so the offline demo still works.
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path

import pandas as pd

from nih.config.constants import KB_CHUNKS_FILENAME
from nih.config.settings import Settings, get_settings
from nih.llm.factory import Embedder, get_embedder

logger = logging.getLogger(__name__)


class KnowledgeIndex:
    """The loaded knowledge-vault chunk table plus an embedder (or `None`)."""

    def __init__(self, chunks: pd.DataFrame, embedder: Embedder | None) -> None:
        self.chunks = chunks
        self.embedder = embedder


_singleton_lock = threading.Lock()
_singleton: KnowledgeIndex | None = None


def _load_index(settings: Settings) -> KnowledgeIndex:
    """Read `kb_chunks.parquet` and build an embedder, falling back to `None`."""
    path = Path(settings.kb_index_dir) / KB_CHUNKS_FILENAME
    chunks = pd.read_parquet(path, engine="pyarrow")

    embedder: Embedder | None
    try:
        embedder = get_embedder(settings)
    except Exception as exc:  # noqa: BLE001 - offline/no-key fallback must not raise
        logger.warning("no embedder available, knowledge search is BM25-only", exc_info=exc)
        embedder = None
    return KnowledgeIndex(chunks=chunks, embedder=embedder)


def get_knowledge_index(settings: Settings | None = None) -> KnowledgeIndex:
    """Return a `KnowledgeIndex`, cached process-wide when `settings` is omitted.

    Args:
        settings: Explicit settings to build a fresh, unshared index from
            (what tests use). Omitted means the process-wide singleton built
            from `get_settings()`.

    Returns:
        A loaded `KnowledgeIndex`.
    """
    global _singleton

    if settings is not None:
        return _load_index(settings)

    with _singleton_lock:
        if _singleton is None:
            _singleton = _load_index(get_settings())
        return _singleton


def reset_knowledge_index_cache() -> None:
    """Clear the process-wide `KnowledgeIndex` singleton (test-only)."""
    global _singleton
    with _singleton_lock:
        _singleton = None
