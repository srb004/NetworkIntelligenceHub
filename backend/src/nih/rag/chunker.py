"""Markdown chunking for the knowledge vault, by heading and table row.

Where this sits in the flow:
    qih_telecom_synthetic_v1/knowledge_vault/*.md (read-only) ->
    [this module] -> scripts/build_kb_index.py (embeds + writes the index) ->
    nih.rag.retriever.

What it does:
    `chunk_markdown_doc` splits one document's raw Markdown into retrievable
    `Chunk`s: one chunk per heading section (`#`/`##`/`###`), except a
    Markdown table, whose rows are split one chunk per row with the header
    row repeated in each -- so a single buried known-issue row (e.g.
    KI-7712 in KV-001's "Known issues" table) is independently retrievable.

Key domain notes:
    - A document's H1 is its title, never included in `section_path` (the
      title is already carried on every `Chunk` separately); the path is the
      chain of H2/H3 headings seen so far. A document with no H2/H3 at all
      (6 of the 12 vault docs are a single flat H1 + body) produces exactly
      one chunk, with `section_path` falling back to the title.
    - A line is a table header only if the *next* line is a pure separator
      row (`|---|---|`-shaped). This deliberately does not fire on KV-001's
      subtitle line ("Vendor X | Cell-site router family XC-200 series | ..."),
      which contains pipes but has no separator row after it.
    - `content_hash` is `sha256` of the chunk's stripped text, used by
      scripts/build_kb_index.py to skip re-embedding unchanged chunks across
      rebuilds.
    - `chunk_search_text` (not `Chunk.text` alone) is what gets embedded and
      BM25-scored: a chunk's body text often never repeats its own heading or
      document title verbatim (e.g. KV-006's "Preconditions" section body is
      a plain bullet list, never the word "preconditions"), so a query that
      names the section/document loses the exact-match signal entirely
      without it. Confirmed against the real index: BM25-only on bare `text`
      ranked KV-006 below three unrelated documents for "preconditions for
      traffic steering to neighbour cells"; with title + section_path
      prepended, KV-006 is rank 1.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date

from pydantic import BaseModel

_HEADING_RE = re.compile(r"^(#{1,3})\s+(.+?)\s*$")
# A GFM table separator row: one or more "---"/":---"/"---:"/":---:" cells,
# pipe-delimited, with optional leading/trailing "|" and surrounding spaces.
_SEPARATOR_RE = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)+\|?\s*$")


class Chunk(BaseModel):
    """One retrievable passage from the knowledge vault."""

    chunk_id: str
    doc_id: str
    title: str
    doc_type: str
    owner: str
    doc_date: date
    section_path: str
    text: str
    content_hash: str


def _row_cells(line: str) -> list[str]:
    """Split a pipe-delimited table row into trimmed cell values."""
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def _is_table_header(line: str, next_line: str | None) -> bool:
    """A table header row has at least one '|' and a separator row right after it."""
    if "|" not in line or next_line is None:
        return False
    return bool(_SEPARATOR_RE.match(next_line))


def chunk_markdown_doc(
    *,
    doc_id: str,
    title: str,
    doc_type: str,
    owner: str,
    doc_date: date,
    raw_markdown: str,
) -> list[Chunk]:
    """Split one document's Markdown into heading/table-row chunks.

    Args:
        doc_id: Knowledge-vault document id, e.g. "KV-001".
        title: Document title (from `_doc_index.csv`), used as the
            `section_path` fallback for content with no H2/H3 above it.
        doc_type: Document type, e.g. "Release notes".
        owner: Owning team, e.g. "Vendor X".
        doc_date: Publication date (from `_doc_index.csv`); gates
            `nih.tools.asof.kb_doc_visible`.
        raw_markdown: The document's full raw Markdown text.

    Returns:
        One `Chunk` per heading section, or one `Chunk` per data row for any
        Markdown table within a section (header row repeated in each).
    """
    lines = raw_markdown.splitlines()
    # (level, heading_text) stack for the active H2/H3 chain. H1 is the
    # document title and is never pushed here.
    heading_path: list[tuple[int, str]] = []
    sections: list[tuple[str, str]] = []  # (section_path, text)
    buffer: list[str] = []

    def path_str(extra: str | None = None) -> str:
        base = " > ".join(text for _, text in heading_path) if heading_path else title
        return f"{base} > {extra}" if extra else base

    def flush_buffer() -> None:
        text = "\n".join(buffer).strip()
        buffer.clear()
        if text:
            sections.append((path_str(), text))

    i, n = 0, len(lines)
    while i < n:
        line = lines[i]

        heading_match = _HEADING_RE.match(line)
        if heading_match:
            flush_buffer()
            level = len(heading_match.group(1))
            heading_text = heading_match.group(2)
            if level == 1:
                heading_path.clear()
            else:
                heading_path = [h for h in heading_path if h[0] < level]
                heading_path.append((level, heading_text))
            i += 1
            continue

        next_line = lines[i + 1] if i + 1 < n else None
        if _is_table_header(line, next_line):
            flush_buffer()
            header_line, separator_line = line, next_line
            assert separator_line is not None  # narrowed by _is_table_header
            i += 2
            while i < n:
                row_line = lines[i]
                if not row_line.strip() or "|" not in row_line or _HEADING_RE.match(row_line):
                    break
                first_cell = next(iter(_row_cells(row_line)), "")
                row_text = "\n".join([header_line, separator_line, row_line])
                sections.append((path_str(first_cell or None), row_text))
                i += 1
            continue

        buffer.append(line)
        i += 1

    flush_buffer()

    chunks: list[Chunk] = []
    for sequence, (section_path, text) in enumerate(sections):
        # Hashed over the same representation that gets embedded (title +
        # section_path + text, see chunk_search_text), so the embedding
        # cache in scripts/build_kb_index.py correctly invalidates when a
        # heading changes even if the body text itself did not.
        search_text = chunk_search_text(title, section_path, text)
        content_hash = hashlib.sha256(search_text.encode("utf-8")).hexdigest()
        chunks.append(
            Chunk(
                chunk_id=f"{doc_id}::{sequence:03d}",
                doc_id=doc_id,
                title=title,
                doc_type=doc_type,
                owner=owner,
                doc_date=doc_date,
                section_path=section_path,
                text=text,
                content_hash=content_hash,
            )
        )
    return chunks


def chunk_search_text(title: str, section_path: str, text: str) -> str:
    """Build the text that gets embedded and BM25-scored for one chunk.

    Prepends the document title and section path to the chunk's body, so a
    query naming a heading or document (e.g. "preconditions for traffic
    steering") can exact-match it even though the body text itself never
    repeats its own heading. `Chunk.text` (the body alone) is still what is
    returned to callers as the citable snippet -- only the scored
    representation changes.

    Args:
        title: Document title.
        section_path: The chunk's heading path (see `chunk_markdown_doc`).
        text: The chunk's body text.

    Returns:
        `"{title}\\n{section_path}\\n{text}"`.
    """
    return f"{title}\n{section_path}\n{text}"
