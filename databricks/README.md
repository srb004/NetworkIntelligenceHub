# databricks/

Databricks Asset Bundle (`nih_data`) for the Network Intelligence Hub data pipeline: schemas
and volumes, then bronze → reference → eval (M2-A, this milestone), then silver → gold (M2-B).

## Layout

```
databricks/
├── databricks.yml                        # bundle "nih_data": variables, target "dev"
├── resources/
│   └── nih_data_foundation.job.yml       # job: 00 -> 01 -> 02 -> 03 notebook tasks
└── notebooks/
    ├── _common.py                        # shared helpers (%run from 00/01/02/03)
    ├── 00_setup_schemas_volumes.py       # creates nih_* schemas + 3 volumes (idempotent)
    ├── 01_bronze_load.py                 # 18 CSVs -> <catalog>.nih_bronze.*
    ├── 02_reference_load.py              # reference CSVs + kv_doc_index -> <catalog>.nih_reference.*
    └── 03_eval_load.py                   # eval CSVs -> <catalog>.nih_eval.* (answer key, isolated)
```

Notebooks are plain `.py` files in Databricks **source format** (`# Databricks notebook
source`, `# COMMAND ----------`, `# MAGIC %md`) — they carry no outputs in git, and Databricks
renders them as notebooks in the workspace once deployed.

## Configuration

| Variable | Value (target `dev`) | Notes |
|---|---|---|
| `catalog` | `dbx_migration_poc` | Shared catalog — this bundle only ever creates/touches `nih_*` schemas inside it. |
| `warehouse_id` | `0419731c9b641b8d` | Serverless Starter Warehouse (2X-Small); used by agents/Power BI from M3 onward. |
| `job_cluster_id` | `1201-091010-7wm6610z` | Existing "Primary Compute" cluster; confirmed Unity-Catalog-capable (`USER_ISOLATION`, DBR 18.0) before use. |

Authentication is via the `CD_Cluster` CLI profile (OAuth) only — no tokens in any file here.

## Schemas and volumes (created by `00_setup_schemas_volumes`)

- Schemas: `nih_bronze`, `nih_reference`, `nih_silver`, `nih_gold`, `nih_eval`.
- Volumes: `nih_bronze.raw_files`, `nih_reference.kb_docs`, `nih_eval.answer_key`.

`nih_eval` is the answer key — see CLAUDE.md hard rule #2. Agents, tools, prompts, and the
portal must never read it; only `tests/eval/` harness code may. `03_eval_load.py` documents
(but does not execute) the `GRANT`/`REVOKE` statements that keep the agent identity off this
schema.

## Validate / deploy / run

```bash
cd databricks
databricks bundle validate -t dev
databricks bundle deploy -t dev
# upload raw files first -- see ../scripts/upload_raw.md / `just upload-raw`
databricks bundle run nih_data_foundation -t dev
```

`databricks bundle run` executes `00 -> 01 -> 02 -> 03` in order. Each notebook prints a
table/expected/actual/status row-count summary and raises if any table doesn't match the
expected count (see `qih_telecom_synthetic_v1/README.md` for the bronze counts; reference/eval
counts were counted directly from the source CSVs, since no README table covers those).

**Ordering note:** the volumes referenced by `just upload-raw` must exist before you upload
into them, so `00_setup_schemas_volumes` needs to run once before the upload — either as a
standalone task run (`databricks bundle run nih_data_foundation -t dev --only
00_setup_schemas_volumes`) or by accepting that the first full job run's `01_bronze_load` task
will fail until the upload has happened. Re-running the full job afterwards is safe and
idempotent either way.

## What each notebook does

- **`00_setup_schemas_volumes`** — `CREATE SCHEMA IF NOT EXISTS` / `CREATE VOLUME IF NOT
  EXISTS` for everything above.
- **`01_bronze_load`** — loads the 18 `qih_telecom_synthetic_v1/bronze/*.csv` files as-is
  (every column stays a string; `multiLine` + quote-escape so ticket/work-note free text with
  embedded newlines and commas parses correctly), with audit columns `_source_file`,
  `_ingested_at_utc`, `_row_hash`, table/column comments from `data_dictionary.csv`, and
  `overwrite` so reruns are idempotent.
- **`02_reference_load`** — same pattern for `taxonomy`, `action_catalog`, `kpi_definitions`,
  `query_library`, `data_dictionary`, plus `knowledge_vault/_doc_index.csv` as `kv_doc_index`.
- **`03_eval_load`** — same pattern for `ground_truth_incidents`, `replay_scenarios`,
  `ticket_labels`, into the isolated `nih_eval` schema.

## Filled in by

**M2-A** (this milestone — bundle, upload, bronze/reference/eval load). **M2-B** adds silver
cleaning and gold tables as further resources in this bundle. **M4** adds the Vector Search
index for the knowledge vault.
