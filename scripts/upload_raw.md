# Uploading the raw reference pack to Databricks

Documents the `just upload-raw` recipe, which copies files from the read-only
`qih_telecom_synthetic_v1/` reference pack into the Unity Catalog volumes created by
`databricks/notebooks/00_setup_schemas_volumes.py`. **This copies, it never modifies, moves, or
deletes anything in `qih_telecom_synthetic_v1/`.**

## Mapping

| Source (local, read-only) | Destination (Databricks volume) |
|---|---|
| `qih_telecom_synthetic_v1/bronze/*` | `/Volumes/<catalog>/nih_bronze/raw_files/bronze/` |
| `qih_telecom_synthetic_v1/reference/*` | `/Volumes/<catalog>/nih_bronze/raw_files/reference/` |
| `qih_telecom_synthetic_v1/knowledge_vault/*` | `/Volumes/<catalog>/nih_reference/kb_docs/` |
| `qih_telecom_synthetic_v1/knowledge_vault/_doc_index.csv` (again, renamed) | `/Volumes/<catalog>/nih_reference/kb_docs/doc_index.csv` |
| `qih_telecom_synthetic_v1/eval/*` | `/Volumes/<catalog>/nih_eval/answer_key/` |

**Why the doc index is uploaded twice:** Spark's Hadoop-based file readers treat any file
starting with `_` (or `.`) as a hidden/temp output marker (like the classic `_SUCCESS` file)
and silently exclude it from reads — even when given that exact file's path. Loading
`_doc_index.csv` as a table failed with a confusing "unable to infer schema" error until it was
staged under a second, non-underscore name (`doc_index.csv`) for `02_reference_load.py` to read.
The original `_doc_index.csv` copy is left in place too, since other tooling (e.g. the RAG
pipeline in M4) may expect the knowledge vault folder to mirror the source exactly.

`<catalog>` defaults to `dbx_migration_poc` (see `databricks/databricks.yml`); override with
`just upload-raw catalog=<name>` if needed.

## Prerequisites

1. `00_setup_schemas_volumes` must have already run (or be run as a standalone task) so the
   three destination volumes exist — `databricks fs cp` can create subdirectories inside a
   volume, but not the Unity Catalog volume object itself.
2. Databricks CLI logged in via the `CD_Cluster` OAuth profile (`databricks auth login --host
   <workspace> --profile CD_Cluster`). No tokens are stored in this repo.

## What it runs

```bash
just upload-raw
```

is equivalent to:

```bash
databricks fs cp -r qih_telecom_synthetic_v1/bronze          dbfs:/Volumes/<catalog>/nih_bronze/raw_files/bronze          --overwrite -p CD_Cluster
databricks fs cp -r qih_telecom_synthetic_v1/reference        dbfs:/Volumes/<catalog>/nih_bronze/raw_files/reference        --overwrite -p CD_Cluster
databricks fs cp -r qih_telecom_synthetic_v1/knowledge_vault  dbfs:/Volumes/<catalog>/nih_reference/kb_docs                 --overwrite -p CD_Cluster
databricks fs cp -r qih_telecom_synthetic_v1/eval             dbfs:/Volumes/<catalog>/nih_eval/answer_key                   --overwrite -p CD_Cluster
```

`--overwrite` makes reruns idempotent (re-uploading after a reference-pack rebuild just
replaces the files). `-r` copies every file in the source folder into the destination folder.

## Verifying

```bash
databricks fs ls dbfs:/Volumes/<catalog>/nih_bronze/raw_files/bronze -p CD_Cluster
databricks fs ls dbfs:/Volumes/<catalog>/nih_eval/answer_key -p CD_Cluster
```
