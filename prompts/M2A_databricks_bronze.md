# Claude Code prompt – Milestone M2 Part A: Databricks setup, upload, bronze/reference/eval load

> M2 is split into two gated parts:
> **M2-A (this prompt)** – bundle, schemas, volumes, upload, bronze + reference + eval tables, row-count checks.
> **M2-B (next prompt)** – silver cleaning, gold tables, data-quality and EDA notebook.
>
> **Before pasting, do these yourself (outside Claude Code):**
> 1. Install the Databricks CLI (v0.230 or later): `winget install Databricks.DatabricksCLI`, then check with `databricks -v`.
> 2. Log in with OAuth (no token in files): `databricks auth login --host https://<your-workspace-host> --profile CD_Cluster`.
> 3. Done: config values are filled into Step 1 below.
>
> Start Claude Code in `Desktop\Verizon_POC` in **plan mode** and paste everything below the line.

---

We are starting **Milestone M2 – Part A** (Analyze stage, data foundation) of the Network Intelligence Hub.

**Read first:** `CLAUDE.md`, `docs/03_milestones.md` (M2), `docs/05_data_plan.md`, `qih_telecom_synthetic_v1/README.md`,
`qih_telecom_synthetic_v1/reference/data_dictionary.csv`, and the skills `coding-standards`,
`verizon-rca-project-context` and `telecom-network-analytics`.

### Step 0 – Housekeeping commit
Uncommitted changes exist: `.gitignore` (fixed: `data/` → `/data/`, because the old rule hid the `nih/data`
package), `docs/03_milestones.md` (status update), `justfile` (added `set windows-shell` so recipes run on Windows cmd), and the untracked `backend/src/nih/data/`. Check that
`backend/src/nih/data/__init__.py` has a proper module docstring, then propose the commit
`chore: track nih.data package, fix gitignore` and wait for my approval.

### Step 1 – Configuration (already collected, non-secret)
Use these values in the bundle config. Confirm them back to me before writing files:
- Workspace host: `https://adb-3666479212731434.14.azuredatabricks.net`
- CLI auth profile: `CD_Cluster` (OAuth; already logged in)
- Catalog: **`dbx_migration_poc`** (existing, shared with another POC, so create ONLY our `nih_*` schemas; never
  touch other schemas in this catalog). `nih` = Network Intelligence Hub.
- SQL warehouse ID: `0419731c9b641b8d` (Serverless Starter Warehouse, 2X-Small), used later by agents and Power BI.
- Job compute: existing cluster **`1201-091010-7wm6610z`** ("Primary Compute", currently terminated; the job will start
  it). First run `databricks clusters get 1201-091010-7wm6610z -p CD_Cluster` and check that it is **Unity Catalog
  enabled** (data_security_mode SINGLE_USER/USER_ISOLATION, a recent DBR). If it is not UC-capable, tell me and propose
  serverless job compute instead.
Authentication uses the CLI profile only. **Never** put tokens in files, and never read `.env`.

### Step 2 – Databricks Asset Bundle (`databricks/`)
Create:
```
databricks/
├── databricks.yml                  # bundle "nih_data"; variables: catalog, warehouse_id; target "dev" (host, profile CD_Cluster)
├── resources/nih_data_foundation.job.yml   # job with tasks 00 → 01 → 02 → 03 (notebook tasks)
├── notebooks/
│   ├── 00_setup_schemas_volumes.py # schemas + volumes (idempotent)
│   ├── 01_bronze_load.py           # 18 CSVs → <catalog>.nih_bronze.*
│   ├── 02_reference_load.py        # reference CSVs + kv_doc_index → <catalog>.nih_reference.*
│   └── 03_eval_load.py             # eval CSVs → <catalog>.nih_eval.* (answer key, isolated)
└── README.md                       # how to validate / deploy / run, what each notebook does
```
- Notebooks use Databricks **source format** (`# Databricks notebook source`, `# COMMAND ----------`, `# MAGIC %md`),
  with no outputs in git. The first cell is markdown: purpose, inputs, outputs, assumptions, how to rerun.
- Catalog name comes from a **job parameter / widget** (`catalog`); no hard-coded catalog anywhere.
- **Schemas:** `nih_bronze`, `nih_reference`, `nih_silver`, `nih_gold`, `nih_eval`.
  **Volumes:** `nih_bronze.raw_files`, `nih_reference.kb_docs`, `nih_eval.answer_key`.
- Use `nih_*` names only. No "qih" in any table, schema or job name.

### Step 3 – Upload raw files (read-only source, copy only)
Add a `justfile` target `upload-raw` (and a documented `scripts/upload_raw.md`) that runs the Databricks CLI with
profile `CD_Cluster` to copy:
- `qih_telecom_synthetic_v1/bronze/*` → `/Volumes/<catalog>/nih_bronze/raw_files/bronze/`
- `qih_telecom_synthetic_v1/reference/*` → `/Volumes/<catalog>/nih_bronze/raw_files/reference/`
- `qih_telecom_synthetic_v1/knowledge_vault/*` → `/Volumes/<catalog>/nih_reference/kb_docs/`
- `qih_telecom_synthetic_v1/eval/*` → `/Volumes/<catalog>/nih_eval/answer_key/`

Never modify or move anything in `qih_telecom_synthetic_v1/`. Ask me before running the upload.

### Step 4 – Load logic (bronze is faithful to the source)
- Read every CSV with `header=true`, **`multiLine=true`, `escape='"'`** (ticket descriptions and work notes contain
  newlines and commas), all columns as **string** in bronze (casting happens in silver, M2-B).
- Add audit columns: `_source_file`, `_ingested_at_utc`, `_row_hash`.
- Write as Delta with `overwrite` (idempotent) and add table and column comments from `data_dictionary.csv` where present.
- `02_reference_load`: taxonomy, action_catalog, kpi_definitions, query_library, data_dictionary, and
  `knowledge_vault/_doc_index.csv` as `kv_doc_index`.
- `03_eval_load`: ground_truth_incidents, replay_scenarios, ticket_labels into `nih_eval`. Add a markdown cell and a
  README note: agents' service principal / SQL user must have **no grant** on `nih_eval`. Write the GRANT/REVOKE
  statements as documented SQL, but do not execute them yet.

### Step 5 – Row-count validation (in 01/02/03)
Assert the counts against the source README: inventory_sites 50, inventory_cells 150, inventory_transport_nodes 55,
inventory_transport_links 55, inventory_sw_history 81, inventory_vendors 5, inventory_cell_neighbors 1,200,
pm_cell_15min 416,194, pm_transport_5min 459,030, fm_alarms 1,198, tt_tickets 67, chg_changes 37,
chg_change_targets 241, fo_dispatches 23, care_contacts 1,438, ctx_venues 2, ctx_events 6, ctx_weather_hourly 1,394.
Print a summary table (table, expected, actual, status) and fail the task on any mismatch. A mismatch on
tt_tickets usually means a multiLine/escape problem.

### Step 6 – Run (ask before each command)
`databricks bundle validate -t dev` → `databricks bundle deploy -t dev` → `just upload-raw` →
`databricks bundle run nih_data_foundation -t dev`. Show me the row-count summary.

### Standards
Follow the coding-standards skill: header docstring/markdown on every notebook and script, step comments, no magic
numbers (expected counts in one dict with a comment citing the source README), logging, no secrets.

### Finish
Commit (with my approval): `feat(databricks): M2-A bundle, upload, bronze/reference/eval load`. Do not push.
Update `docs/03_milestones.md`: add an "M2-A ✅" note under M2. Reply with the checkpoint format and **stop**.
Do not start silver/gold.
