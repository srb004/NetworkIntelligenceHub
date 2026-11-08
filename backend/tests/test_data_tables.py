"""Tests for nih.data.tables.

Where this sits in the flow:
    Enforces CLAUDE.md hard rule 2: agents/tools must never reach `nih_eval`.

What it does:
    Scans `TABLE_MAP`'s resolved schema values, and the module's own source
    text, for any trace of the eval schema. Also checks `resolve()` behaviour.
"""

from __future__ import annotations

import inspect

import pytest

from nih.data import tables
from nih.data.tables import TABLE_MAP, resolve


def test_table_map_has_no_eval_schema_entries() -> None:
    """No `TableRef` in `TABLE_MAP` may point at the `nih_eval` schema."""
    eval_entries = [name for name, ref in TABLE_MAP.items() if ref.schema == "nih_eval"]
    assert eval_entries == []


def test_tables_module_source_never_mentions_nih_eval() -> None:
    """Belt-and-suspenders: the literal string "nih_eval" must not appear in the module."""
    source = inspect.getsource(tables)
    assert "nih_eval" not in source


def test_resolve_known_table_returns_its_ref() -> None:
    """A known logical name resolves to its schema/table."""
    ref = resolve("fact_alarms")
    assert ref.schema == "nih_gold"
    assert ref.table == "fact_alarms"


def test_resolve_unknown_table_raises_with_helpful_message() -> None:
    """An unknown logical name raises KeyError listing valid names."""
    with pytest.raises(KeyError, match="unknown logical table name 'not_a_table'"):
        resolve("not_a_table")
