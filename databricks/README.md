# databricks/

Databricks notebooks, SQL, and job definitions for the data pipeline: bronze → silver → gold,
plus the vector index used by the RAG knowledge base.

## What will live here

- Numbered notebooks per layer (e.g. `01_bronze_load`, `02_silver_normalize`, `03_gold_marts`),
  one Unity Catalog schema per layer (`nih_bronze`, `nih_silver`, `nih_gold`, `nih_eval`).
- Job/workflow definitions wiring the notebooks together.
- Vector Search index setup for the knowledge vault (`knowledge_vault/`) used by the RAG agent.
- Data-quality checks run at the end of each layer.

See `docs/02_architecture.md` and `docs/05_data_plan.md` for the full pipeline design and
schema details.

## Filled in by

**M2** (Databricks data foundation: bronze → silver → gold + data-quality report) and
**M4** (knowledge vault RAG / vector index).
