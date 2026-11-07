"""Data access layer for Databricks and the DuckDB offline fallback.

Where this sits in the flow:
    Databricks Unity Catalog (nih_gold) or local DuckDB -> [nih.data] -> nih.tools.

What it does:
    Will provide connection management and read-only query execution against the
    gold-layer tables, selected at runtime via `Settings.data_backend`
    (databricks|duckdb).

Key domain notes:
    - Queries must stay read-only and as_of-aware; see docs/05_data_plan.md.
    - Implemented starting in M3 (data access layer + as_of-safe agent tools).
"""
