# Claude Code prompt – Milestone M3 Part A: data access layer + as_of-safe evidence tools

> M3 is split into two gated parts:
> **M3-A (this prompt)** – the `nih.data` access layer (Databricks + DuckDB fallback), the evidence model, the core
> evidence tools, and leakage tests.
> **M3-B (next)** – query-library tools Q01–Q20, the deterministic action-precondition checker, and anomaly detection.
>
> Prerequisite: M2 committed (`5b666a9`). Start Claude Code in `Desktop\Verizon_POC` in **plan mode** and paste
> everything below the line.

---

We are starting **Milestone M3 – Part A** (Construct stage) of the Network Intelligence Hub.

**Read first:** `CLAUDE.md`, `docs/02_architecture.md`, `docs/03_milestones.md` (M3), `docs/05_data_plan.md`,
`docs/data_dictionary_gold.md`, `backend/src/nih/config/settings.py`, and the skills `coding-standards`,
`verizon-rca-project-context` and `telecom-network-analytics`. Show me a plan (modules, classes, tests) and
**wait for approval**.

### Why this matters
These tools are the **only** way the agents (M5) will see data. If a tool leaks information from after the replay
time (`as_of`), the demo is invalid, because the agent would be "cheating". If a tool returns uncited data, the UI
can't show evidence. Correctness and auditability come before cleverness.

### 1. Data access layer – `backend/src/nih/data/`
```
data/
├── base.py            # DataBackend protocol: query(sql, params) -> pandas.DataFrame; read-only; table() name resolver
├── databricks.py      # Databricks SQL warehouse backend
├── duckdb_backend.py  # DuckDB over local parquet exports (offline fallback)
├── factory.py         # get_backend() chooses via settings.data_backend
├── tables.py          # logical name -> physical name map, e.g. "dim_site" -> dbx_migration_poc.nih_gold.dim_site
└── errors.py          # DataUnavailableError, LeakageGuardError, QueryNotAllowedError
```
- **Databricks auth:** use the existing CLI profile `CD_Cluster` (OAuth) through the Databricks SDK
  `Config(profile=...)` as the credentials provider for `databricks-sql-connector`. Add settings fields
  `databricks_profile` (default `CD_Cluster`) and `databricks_warehouse_id` (default `0419731c9b641b8d`), and derive
  the http_path from the warehouse ID. No token in any file, and never read `.env` in chat. Keep the existing
  token field only as an optional fallback.
- **Read-only guard:** reject any SQL that is not a single `SELECT`/`WITH` statement (raise `QueryNotAllowedError`).
  Always use bound parameters, never string formatting of values.
- **Never** resolve or query anything in `nih_eval` (`tables.py` must not contain eval tables; add a test).
- **Portable SQL:** write tool SQL in a subset that runs on both Databricks SQL and DuckDB. Where they differ, keep
  small dialect adapters in one place. Do **not** depend on the UC function `fn_csr_sw_asof` in tools; implement the
  same logic as plain SQL over the software history so DuckDB works too.
- **DuckDB fallback:** `scripts/export_gold_parquet.py` exports every gold table, the needed silver tables
  (sw_history, alarms, tickets, changes, change targets, care, dispatches) and the reference tables from Databricks to
  `data/parquet/<layer>/<table>.parquet` (gitignored). The DuckDB backend registers them as views with the same
  logical names. Add `just export-parquet`.
- **Simple caching:** an in-process LRU cache keyed by (sql, params) to keep the demo fast; configurable, off in tests.

### 2. Evidence model – `backend/src/nih/tools/evidence.py`
Pydantic v2 models used by every tool:
```
Evidence:  evidence_id, tool_name, title, summary (1–2 plain sentences), verdict ("supports" | "contradicts" | "neutral" | None),
           rows (list[dict], capped, e.g. 50) , row_count, columns, source_tables, query_id (optional),
           time_window (start, end), as_of, generated_at, notes
ToolResult: evidence: list[Evidence], warnings: list[str]
```
The summary must state numbers with units (e.g. "R3 venue CSRs: max loss 4.29% at 95% util; R4: 0.004%").

### 3. as_of / leakage rules (enforced in a single helper module `tools/asof.py`, used by every tool)
| Data | Visible only if |
|---|---|
| Cell PM | `ts_local ≤ as_of` **and** `file_received_ts ≤ as_of` (late files are invisible until they arrive) |
| Transport PM | `ts_local ≤ as_of` (no arrival column, as documented) |
| Alarms | `received_time ≤ as_of`. "Active" = raised ≤ as_of and (cleared is NULL or cleared > as_of); hide the cleared time if it is after as_of |
| Tickets | `created ≤ as_of`. If resolved/closed after as_of, **mask** status → "Open", and set resolution_code, resolved/closed timestamps and parent link to NULL. **work_notes:** keep only lines whose leading time-stamp is ≤ as_of (notes are terse lines like `13:45 …`); drop untimestamped lines unless the ticket was closed before as_of |
| Changes | Only changes with `actual_start ≤ as_of` (or `planned_start ≤ as_of` if not started). Mask actual_end/status if after as_of |
| Software state | sw_history rows with `effective_from ≤ as_of < coalesce(effective_to, ∞)` |
| Dispatches / care | Event time ≤ as_of; mask later fields |
| Inventory / reference | Always visible (static) |
| Events / weather | Calendar and forecasts visible; observed weather only ≤ as_of |

### 4. Core evidence tools – `backend/src/nih/tools/` (one module per domain; typed inputs with `as_of`)
- `network.py` – `get_site_kpis(site_ids, as_of, window)`, `get_cell_kpis(cell_ids|site_ids, …)`,
  `get_kpi_baseline(site_ids, as_of, compare_to="same_hour_prev_week"|"prev_event")`.
- `transport.py` – `get_csr_transport(node_ids|site_ids, as_of, window)` (CSR-level: max/p95 loss and util),
  `compare_rings(ring_a, ring_b, as_of, window, util_band_pp=10)` (control group at comparable utilisation; uses
  CSR-level data, not the diluted ring table), `utilisation_history(node_ids, level, before=as_of)` ("did these CSRs
  carry this load before, and with what loss?").
- `alarms.py` – `get_active_alarms(site_ids|ring_id, as_of)`, `alarm_storm_summary(as_of, window)` (grouped by type,
  root vs symptom hints, maintenance flag respected).
- `changes.py` – `get_recent_changes(site_ids|ring_ids, as_of, lookback_days=7)`, `get_sw_footprint(build, as_of)`,
  `get_sw_state(node_ids, as_of)`.
- `topology.py` – `get_ring_members(ring_id)`, `get_site_context(site_id)` (ring, CSR, uplink, provider, weather zone,
  power backup), `get_neighbors_with_headroom(cell_id|site_id, as_of)`.
- `context.py` – `get_events(as_of, window)` (with venue-proximate sites), `get_weather_alerts(as_of)`,
  `get_power_status(as_of)`.
- `impact.py` – `get_tickets(site_ids|ring_id, as_of, window)`, `get_care_contacts(…)`, `get_dispatches(…)`.
- `registry.py` – a list of tool specs (name, description written **for an LLM**, input schema) so M5 can bind them
  to LangGraph/LangChain without rewriting.

Every tool: module header docstring, Google docstring, step comments, logging of (tool, args, as_of, row_count,
duration_ms), returns `ToolResult`. Thresholds go in `nih.config` as named constants with source comments.

### 5. Tests – `backend/tests/` (DuckDB + small fixtures by default; Databricks tests marked `@pytest.mark.integration`)
- Unit: read-only guard, param binding, the eval-table exclusion, every as_of rule (cell PM late file invisible,
  alarm cleared later shows as active, ticket masked, work_notes trimmed, change in future hidden, sw_state flips at
  `effective_from`).
- **Hero leakage tests at `as_of = 2026-10-30 19:15`** (integration, against real data):
  - `get_sw_footprint("7.5.0")` → exactly 14 CSRs (MKC021–032 and MKC009/010).
  - `compare_rings("R3","R4")` over 18:30–19:15 → R3 loss ≫ R4 at comparable util.
  - `utilisation_history` for R3 venue CSRs → high util on 17 Oct with ~0 loss.
  - `get_recent_changes` for R3 → includes CHG-1027-014 and **excludes** CHG-1030-E01 (21:20) and CHG-1031-E02.
  - No ticket text contains the vendor TAC / KI-7712 match (00:40 on 31 Oct).
  - At `as_of = 2026-10-31 04:00`, the sw_state for MKC021 is back on 7.4.2 (the rollback is visible after the fact).
- **Parity test** (integration): the same 5 hero tool calls give the same numbers on Databricks and DuckDB.
- Keep `just lint`, `just typecheck` and `just test` green; integration tests run with `just test-integration`.

### Finish
Update `docs/02_architecture.md` (data layer and tools section) and `docs/03_milestones.md` (M3-A ✅). Add
`docs/tools_catalog.md` listing every tool: purpose, inputs, as_of rule and sample output. Propose the commit
`feat(backend): M3-A data access layer and as_of-safe evidence tools` and wait. Do not push. Reply with the checkpoint
format (include the hero test results) and **stop**.
