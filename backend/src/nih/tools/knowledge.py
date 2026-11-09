"""Knowledge vault search tools: `search_knowledge`, `get_document`, `list_documents`.

Where this sits in the flow:
    nih.rag.index (loads data/kb/kb_chunks.parquet) -> nih.rag.retriever ->
    [this module] -> knowledge_agent (nih.agents, M5) and the Knowledge tab
    (frontend, M9).

What it does:
    Three as_of-safe evidence functions over the knowledge-vault index:
    `search_knowledge` (hybrid search, ranked hits), `get_document` (every
    visible section of one document), and `list_documents` (one row per
    visible document -- no query text needed -- for the Knowledge Base
    page's "browse all" grid and counts header, and for ask_agent to browse
    or count the vault's contents (not in knowledge_agent's narrower,
    curated RCA tool allow-list).

Key domain notes:
    - Unlike every other `nih.tools` module, there is no `DataBackend` here:
      the index is a local parquet file (nih.rag.index), per the M4 task
      brief ("this is the only write the backend makes, kept in the build
      script, not in tools" -- reading it back is likewise local, not
      through nih.data).
    - `snippet` carries each chunk's full text, not a truncated preview: the
      corpus is small enough (~1.5k words total) that no chunk needs cutting,
      and the knowledge_agent (M5) needs the real passage to quote, not a
      preview.
"""

from __future__ import annotations

from datetime import datetime

import pandas as pd
from pydantic import BaseModel

from nih.config.constants import KB_DEFAULT_TOP_K
from nih.rag.index import KnowledgeIndex, get_knowledge_index
from nih.rag.retriever import retrieve
from nih.tools.asof import kb_doc_visible
from nih.tools.evidence import ToolResult, empty_result_with_warning, make_evidence


class SearchKnowledgeArgs(BaseModel):
    """Input schema for `search_knowledge`."""

    query: str
    as_of: datetime
    k: int = KB_DEFAULT_TOP_K
    doc_types: list[str] | None = None


def search_knowledge(
    query: str,
    as_of: datetime,
    k: int = KB_DEFAULT_TOP_K,
    doc_types: list[str] | None = None,
    index: KnowledgeIndex | None = None,
) -> ToolResult:
    """Hybrid-search the knowledge vault (release notes, procedures, runbooks,
    post-incident reports), respecting `as_of` -- a document published after
    `as_of` is never returned.

    Args:
        query: Free-text search query.
        as_of: Replay clock; no document published after this is returned.
        k: Number of hits to return.
        doc_types: Restrict to these `doc_type` values, if given (e.g.
            ["Procedure"]).
        index: Knowledge index to search. Defaults to `get_knowledge_index()`.

    Returns:
        A `ToolResult` with one `Evidence` whose rows are the ranked hits
        (doc_id, title, doc_type, owner, doc_date, section_path, snippet,
        score), or an empty result with a warning if nothing matched.
    """
    index = index or get_knowledge_index()
    result = retrieve(query, as_of, index.chunks, index.embedder, k=k, doc_types=doc_types)

    if not result.hits:
        warning = (
            result.warnings[0] if result.warnings else f"no knowledge-vault matches for {query!r}"
        )
        return empty_result_with_warning(warning)

    rows = pd.DataFrame(
        [
            {
                "doc_id": hit.doc_id,
                "title": hit.title,
                "doc_type": hit.doc_type,
                "owner": hit.owner,
                "doc_date": hit.doc_date,
                "section_path": hit.section_path,
                "snippet": hit.text,
                "score": round(hit.score, 4),
            }
            for hit in result.hits
        ]
    )
    top = result.hits[0]
    summary = f"Top match: {top.doc_id} - {top.section_path} (score {top.score:.3f})"
    evidence = make_evidence(
        evidence_id=f"search_knowledge:{query}:{as_of.isoformat()}",
        tool_name="search_knowledge",
        title=f"Knowledge vault search: {query!r}",
        summary=summary,
        df=rows,
        source_tables=["kb_chunks"],
        as_of=as_of,
        extra_notes=list(result.warnings),
    )
    return ToolResult(evidence=[evidence])


class GetDocumentArgs(BaseModel):
    """Input schema for `get_document`."""

    doc_id: str
    as_of: datetime


def get_document(doc_id: str, as_of: datetime, index: KnowledgeIndex | None = None) -> ToolResult:
    """Every visible section of one knowledge-vault document, as of `as_of`.

    Args:
        doc_id: Knowledge-vault document id, e.g. "KV-001".
        as_of: Replay clock; the whole document is hidden if its `doc_date`
            postdates this.
        index: Knowledge index to read. Defaults to `get_knowledge_index()`.

    Returns:
        A `ToolResult` with one `Evidence` whose rows are the document's
        chunks (chunk_id, section_path, snippet), or an empty result with a
        warning if the id is unknown or not yet visible.
    """
    index = index or get_knowledge_index()
    chunks = index.chunks
    doc_chunks = chunks[chunks["doc_id"] == doc_id]
    if doc_chunks.empty:
        return empty_result_with_warning(f"no document found with id {doc_id!r}")

    visible_mask = doc_chunks["doc_date"].map(lambda d: kb_doc_visible(d, as_of))
    visible = doc_chunks[visible_mask]
    if visible.empty:
        doc_date = doc_chunks.iloc[0]["doc_date"]
        return empty_result_with_warning(
            f"{doc_id} not yet visible as of {as_of.isoformat()} (published {doc_date})"
        )

    rows = visible[
        ["doc_id", "title", "doc_type", "owner", "doc_date", "chunk_id", "section_path", "text"]
    ].rename(columns={"text": "snippet"})
    title = str(visible.iloc[0]["title"])
    doc_type = str(visible.iloc[0]["doc_type"])
    owner = str(visible.iloc[0]["owner"])
    summary = f"{doc_id}: {title} ({doc_type}, {owner}), {len(visible)} section(s)"
    evidence = make_evidence(
        evidence_id=f"get_document:{doc_id}:{as_of.isoformat()}",
        tool_name="get_document",
        title=title,
        summary=summary,
        df=rows,
        source_tables=["kb_chunks"],
        as_of=as_of,
    )
    return ToolResult(evidence=[evidence])


class ListDocumentsArgs(BaseModel):
    """Input schema for `list_documents`."""

    as_of: datetime


def list_documents(as_of: datetime, index: KnowledgeIndex | None = None) -> ToolResult:
    """Every knowledge-vault document visible at `as_of`, one row per document.

    Powers the Knowledge Base page's "how search works" counts header and its
    browse-all-documents grid -- unlike `search_knowledge`, this needs no
    query text, and unlike `get_document`, it summarises every document
    rather than returning one's full sections.

    Args:
        as_of: Replay clock; a document published after this is excluded.
        index: Knowledge index to read. Defaults to `get_knowledge_index()`.

    Returns:
        A `ToolResult` with one `Evidence`, one row per visible document
        (doc_id, title, doc_type, owner, doc_date, section_count), oldest
        `doc_date` first.
    """
    index = index or get_knowledge_index()
    chunks = index.chunks
    visible_mask = chunks["doc_date"].map(lambda d: kb_doc_visible(d, as_of))
    visible = chunks[visible_mask]
    if visible.empty:
        return empty_result_with_warning(
            f"no knowledge-vault documents visible at {as_of.isoformat()}"
        )

    docs = (
        visible.groupby("doc_id", sort=False)
        .agg(
            title=("title", "first"),
            doc_type=("doc_type", "first"),
            owner=("owner", "first"),
            doc_date=("doc_date", "first"),
            section_count=("chunk_id", "count"),
        )
        .reset_index()
        .sort_values("doc_date")
    )
    summary = (
        f"{len(docs)} document(s), {int(docs['section_count'].sum())} section(s) total, "
        f"visible at {as_of.isoformat()}"
    )
    evidence = make_evidence(
        evidence_id=f"list_documents:{as_of.isoformat()}",
        tool_name="list_documents",
        title="Knowledge vault documents",
        summary=summary,
        df=docs,
        source_tables=["kb_chunks"],
        as_of=as_of,
    )
    return ToolResult(evidence=[evidence])
