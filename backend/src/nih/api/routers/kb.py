"""`GET /api/kb/search` -- knowledge vault hybrid search.

Where this sits in the flow:
    nih.tools.knowledge.search_knowledge -> [this module] -> the portal's
    Knowledge Base page (M9).
"""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter

from nih.tools.evidence import ToolResult
from nih.tools.knowledge import get_document, list_documents, search_knowledge

router = APIRouter(prefix="/api/kb", tags=["knowledge"])


@router.get("/documents", response_model=ToolResult)
def get_kb_documents(as_of: datetime) -> ToolResult:
    """List every knowledge-vault document visible at `as_of`.

    Used by the Knowledge Base page's "how search works" counts header and
    its browse-all-documents grid (shown before the visitor searches).

    Args:
        as_of: Replay clock; a document published after this is excluded.

    Returns:
        A `ToolResult` with one `Evidence`, one row per visible document.
    """
    return list_documents(as_of)


@router.get("/search", response_model=ToolResult)
def get_kb_search(q: str, as_of: datetime) -> ToolResult:
    """Hybrid-search the knowledge vault, respecting `as_of` document visibility.

    Args:
        q: Free-text search query.
        as_of: Replay clock; no document published after this is returned.

    Returns:
        A `ToolResult` with one `Evidence` whose rows are the ranked hits.
    """
    return search_knowledge(q, as_of)


@router.get("/document/{doc_id}", response_model=ToolResult)
def get_kb_document(doc_id: str, as_of: datetime) -> ToolResult:
    """Fetch every visible section of one knowledge-vault document.

    Used by the Knowledge Base page's "click to view the document" flow.

    Args:
        doc_id: Knowledge-vault document id, e.g. "KV-001".
        as_of: Replay clock; the whole document is hidden if published after this.

    Returns:
        A `ToolResult` with one `Evidence` whose rows are the document's chunks.
    """
    return get_document(doc_id, as_of)
