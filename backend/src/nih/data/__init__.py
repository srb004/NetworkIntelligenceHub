"""Data access layer for Databricks and the DuckDB offline fallback.

Where this sits in the flow:
    Databricks Unity Catalog (nih_gold) or local DuckDB -> [nih.data] -> nih.tools.

What it does:
    Provides connection management and read-only query execution against the
    gold/silver/reference tables, selected at runtime via
    `Settings.data_backend` (databricks|duckdb) through `nih.data.factory`.

Key domain notes:
    - Queries must stay read-only (`nih.data.base.assert_read_only`) and
      as_of-aware (enforced in `nih.tools.asof`, not here); see
      docs/05_data_plan.md.
    - `nih.data.tables.TABLE_MAP` never contains a `nih_eval` entry.
"""
