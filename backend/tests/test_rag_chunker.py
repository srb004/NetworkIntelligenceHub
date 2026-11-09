"""Tests for nih.rag.chunker.

Where this sits in the flow:
    Verifies the heading/table-row splitting rules the knowledge-vault index
    depends on, against both a synthetic fixture and the real KV-001 file
    (read-only; never modified).
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from nih.rag.chunker import chunk_markdown_doc

# Mirrors KV-001's exact tricky shape: a subtitle line with pipes but no
# separator row, a real table, and a flat numbered list under one heading.
_SYNTHETIC_DOC = """\
# Widget OS 1.0 Release Notes

Vendor Y | Widget family | Document RN-100 | Revision A

## Known issues

| ID | Summary | Workaround |
|---|---|---|
| KI-0001 | Minor cosmetic issue | None needed |
| KI-0002 | Buffer exhaustion above 65% utilisation causes drops | Roll back |

## New features

1.1 Feature one.
1.2 Feature two.
1.3 Feature three.
"""

_VAULT_DIR = Path(__file__).resolve().parents[2] / "qih_telecom_synthetic_v1" / "knowledge_vault"


def test_subtitle_line_with_pipes_is_not_mistaken_for_a_table() -> None:
    """A line with '|' but no following separator row is plain prose, not a table."""
    chunks = chunk_markdown_doc(
        doc_id="KV-TEST",
        title="Widget OS 1.0 Release Notes",
        doc_type="Release notes",
        owner="Vendor Y",
        doc_date=date(2026, 1, 1),
        raw_markdown=_SYNTHETIC_DOC,
    )

    subtitle_chunks = [c for c in chunks if "Vendor Y |" in c.text]
    assert len(subtitle_chunks) == 1
    assert subtitle_chunks[0].section_path == "Widget OS 1.0 Release Notes"


def test_table_splits_one_chunk_per_row_with_header_repeated() -> None:
    """Each known-issue row becomes its own chunk, with the header row repeated."""
    chunks = chunk_markdown_doc(
        doc_id="KV-TEST",
        title="Widget OS 1.0 Release Notes",
        doc_type="Release notes",
        owner="Vendor Y",
        doc_date=date(2026, 1, 1),
        raw_markdown=_SYNTHETIC_DOC,
    )

    ki0002 = next(c for c in chunks if "KI-0002" in c.text and "Buffer exhaustion" in c.text)
    assert ki0002.section_path == "Known issues > KI-0002"
    assert "| ID | Summary | Workaround |" in ki0002.text  # header repeated
    assert "KI-0001" not in ki0002.text  # the other row is not bundled in

    ki0001 = next(c for c in chunks if "KI-0001" in c.text)
    assert ki0001.section_path == "Known issues > KI-0001"
    assert "| ID | Summary | Workaround |" in ki0001.text


def test_flat_numbered_list_is_not_split_into_sub_headings() -> None:
    """'1.1 ...'/'1.2 ...' are plain text, not headings -- they stay in one chunk."""
    chunks = chunk_markdown_doc(
        doc_id="KV-TEST",
        title="Widget OS 1.0 Release Notes",
        doc_type="Release notes",
        owner="Vendor Y",
        doc_date=date(2026, 1, 1),
        raw_markdown=_SYNTHETIC_DOC,
    )

    feature_chunks = [c for c in chunks if c.section_path == "New features"]
    assert len(feature_chunks) == 1
    assert "1.1 Feature one." in feature_chunks[0].text
    assert "1.3 Feature three." in feature_chunks[0].text


def test_chunk_ids_and_content_hash_are_stable_and_unique() -> None:
    """chunk_id is unique per chunk; content_hash is a sha256 hex digest."""
    chunks = chunk_markdown_doc(
        doc_id="KV-TEST",
        title="Widget OS 1.0 Release Notes",
        doc_type="Release notes",
        owner="Vendor Y",
        doc_date=date(2026, 1, 1),
        raw_markdown=_SYNTHETIC_DOC,
    )

    assert len(chunks) == len({c.chunk_id for c in chunks})
    assert all(len(c.content_hash) == 64 for c in chunks)


def test_flat_h1_only_doc_produces_exactly_one_chunk() -> None:
    """A document with only an H1 and a body (no H2/H3) is a single chunk."""
    raw = "# PROC-GNSS-HOLDOVER - GNSS loss of lock\n\nHoldover lasts about 4 hours.\n"

    chunks = chunk_markdown_doc(
        doc_id="KV-012",
        title="PROC-GNSS-HOLDOVER - GNSS loss of lock",
        doc_type="Procedure",
        owner="RAN operations",
        doc_date=date(2026, 1, 14),
        raw_markdown=raw,
    )

    assert len(chunks) == 1
    assert chunks[0].section_path == "PROC-GNSS-HOLDOVER - GNSS loss of lock"
    assert "Holdover lasts about 4 hours." in chunks[0].text


def test_real_kv001_file_has_the_ki_7712_chunk() -> None:
    """The real KV-001 file (read-only) must yield a KI-7712 chunk with its workaround."""
    raw = (_VAULT_DIR / "KV-001_RN_CSR-OS_7.5.0_RevB.md").read_text(encoding="utf-8")

    chunks = chunk_markdown_doc(
        doc_id="KV-001",
        title="CSR-OS 7.5.0 Release Notes - Revision B",
        doc_type="Release notes",
        owner="Vendor X",
        doc_date=date(2026, 10, 19),
        raw_markdown=raw,
    )

    ki_7712 = next(c for c in chunks if "KI-7712" in c.section_path)
    assert ki_7712.section_path == "5. Known issues > KI-7712"
    assert "exceeds roughly 65% of the shaped rate" in ki_7712.text
    assert "SB-HIGHLOAD" in ki_7712.text
    assert "roll back to 7.4.2" in ki_7712.text
