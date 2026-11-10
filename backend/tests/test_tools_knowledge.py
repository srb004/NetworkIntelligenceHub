"""Tests for nih.tools.knowledge (fake KnowledgeIndex; no parquet/network).

Where this sits in the flow:
    End-to-end tool-level tests for search_knowledge/get_document: Evidence
    shape, as_of gating, and empty+warning behaviour.
"""

from __future__ import annotations

from datetime import date, datetime

import pandas as pd

from nih.tools.knowledge import KnowledgeIndex, get_document, list_documents, search_knowledge


def _fake_index() -> KnowledgeIndex:
    chunks = pd.DataFrame(
        [
            {
                "chunk_id": "KV-001::005",
                "doc_id": "KV-001",
                "title": "CSR-OS 7.5.0 Release Notes - Revision B",
                "doc_type": "Release notes",
                "owner": "Vendor X",
                "doc_date": date(2026, 10, 19),
                "section_path": "5. Known issues > KI-7712",
                "text": "Under SB-DEFAULT, utilisation above 65% can exhaust the buffer "
                "for KI-7712. Apply SB-HIGHLOAD or roll back to 7.4.2.",
                "embedding": None,
            },
            {
                "chunk_id": "KV-001::000",
                "doc_id": "KV-001",
                "title": "CSR-OS 7.5.0 Release Notes - Revision B",
                "doc_type": "Release notes",
                "owner": "Vendor X",
                "doc_date": date(2026, 10, 19),
                "section_path": "CSR-OS 7.5.0 Release Notes - Revision B",
                "text": "Vendor X | Cell-site router family XC-200 series | RN-750 | Rev B",
                "embedding": None,
            },
            {
                "chunk_id": "KV-003::000",
                "doc_id": "KV-003",
                "title": "PROC-CSR-ROLLBACK - Roll back CSR software to the previous build",
                "doc_type": "Procedure",
                "owner": "Transport engineering",
                "doc_date": date(2026, 5, 2),
                "section_path": "Steps",
                "text": "Confirm the previous build is present on the standby partition, "
                "set boot to standby, reload.",
                "embedding": None,
            },
        ]
    )
    return KnowledgeIndex(chunks=chunks, embedder=None)


def test_search_knowledge_returns_ki_7712_hit_for_the_primary_scenario_query() -> None:
    result = search_knowledge(
        "packet loss and queue drops under heavy load after router upgrade to 7.5.0",
        as_of=datetime(2026, 10, 30, 19, 15),
        index=_fake_index(),
    )

    assert result.evidence
    top_row = result.evidence[0].rows[0]
    assert top_row["doc_id"] == "KV-001"
    assert "KI-7712" in top_row["section_path"]


def test_search_knowledge_as_of_hides_future_document() -> None:
    result = search_knowledge(
        "buffer exhaustion KI-7712",
        as_of=datetime(2026, 10, 18, 19, 15),
        index=_fake_index(),
    )

    doc_ids = {row["doc_id"] for ev in result.evidence for row in ev.rows}
    assert "KV-001" not in doc_ids


def test_search_knowledge_no_match_returns_empty_with_warning() -> None:
    index = KnowledgeIndex(
        chunks=pd.DataFrame(columns=["doc_id", "doc_date", "text"]), embedder=None
    )

    result = search_knowledge("anything", as_of=datetime(2026, 10, 30, 19, 15), index=index)

    assert result.evidence == []
    assert result.warnings


def test_get_document_returns_every_visible_chunk() -> None:
    result = get_document("KV-001", as_of=datetime(2026, 10, 30, 19, 15), index=_fake_index())

    assert len(result.evidence[0].rows) == 2
    assert {row["chunk_id"] for row in result.evidence[0].rows} == {
        "KV-001::000",
        "KV-001::005",
    }


def test_get_document_hides_document_not_yet_published() -> None:
    result = get_document("KV-001", as_of=datetime(2026, 10, 18, 19, 15), index=_fake_index())

    assert result.evidence == []
    assert "not yet visible" in result.warnings[0]


def test_get_document_unknown_id_returns_empty_with_warning() -> None:
    result = get_document("KV-999", as_of=datetime(2026, 10, 30, 19, 15), index=_fake_index())

    assert result.evidence == []
    assert "no document found" in result.warnings[0]


def test_list_documents_one_row_per_document_with_section_counts() -> None:
    result = list_documents(as_of=datetime(2026, 10, 30, 19, 15), index=_fake_index())

    rows = {row["doc_id"]: row for row in result.evidence[0].rows}
    assert set(rows) == {"KV-001", "KV-003"}
    assert rows["KV-001"]["section_count"] == 2
    assert rows["KV-003"]["section_count"] == 1
    assert rows["KV-001"]["doc_type"] == "Release notes"


def test_list_documents_as_of_hides_future_document() -> None:
    result = list_documents(as_of=datetime(2026, 10, 18, 19, 15), index=_fake_index())

    doc_ids = {row["doc_id"] for row in result.evidence[0].rows}
    assert doc_ids == {"KV-003"}
