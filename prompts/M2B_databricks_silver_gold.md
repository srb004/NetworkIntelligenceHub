# Claude Code prompt – Milestone M2 Part B: silver cleaning, gold tables, data-quality & EDA

> Prerequisite: M2-A done (bronze/reference/eval loaded in `dbx_migration_poc`, commit `beef250`).
> Start Claude Code in `Desktop\Verizon_POC` in **plan mode** and paste everything below the line.

---

We are starting **Milestone M2 – Part B** (Analyze stage) of the Network Intelligence Hub.

**Read first:** `CLAUDE.md`, `docs/05_data_plan.md` (the spec for this milestone), `docs/03_milestones.md`,
`databricks/README.md`, `databricks/notebooks/_common.py`, `qih_telecom_synthetic_v1/README.md`,
`qih_telecom_synthetic_v1/reference/data_dictionary.csv` and `kpi_definitions.csv`, and the skills
`coding-standards`, `telecom-network-analytics` and `verizon-rca-project-context`.
Then show me a plan (notebooks, tables, job changes) and **wait for approval**.

Configuration is unchanged from M2-A: catalog `dbx_migration_poc`, profile `CD_Cluster`, cluster
`1201-091010-7wm6610z`. Only create or replace objects in `nih_silver` and `nih_gold`.

### Deliverables
```
databricks/notebooks/
├── 10_silver_inventory.py     # sites, cells, nodes, links, sw_history, vendors, neighbors
├── 11_silver_pm.py            # pm_cell_15min, pm_transport_5min + gap detection
├── 12_silver_ops.py           # fm_alarms (dedupe, time), tickets, changes(+targets), dispatches, care
├── 13_silver_context.py       # venues, events, weather
├── 20_gold_dimensions.py      # dim_site, dim_cell, topology_edges, fn_csr_sw_asof
├── 21_gold_facts.py           # fact_* tables
├── 22_gold_mart.py            # mart_network_health_15m
└── 30_data_quality_eda.py     # DQ checks + EDA + hero-incident sanity
databricks/resources/nih_transform.job.yml   # new job: 10–13 → 20–22 → 30 (do not re-run bronze)
docs/data_dictionary_gold.md                 # every silver/gold table: grain, keys, columns, meaning
```
Put reusable transform logic (time conversion, gap grid, haversine, counter aggregation) in `_common.py`, or a new
`_transforms.py`, as **pure functions** with docstrings, so they are testable and readable.

### Silver rules
1. **Types:** cast every column using `data_dictionary.csv` dtypes (timestamps, ints, doubles, booleans).
   Unparseable values become NULL and are counted in the DQ notebook.
2. **Time:** every time column gets both `<name>_local` and `<name>_utc`. `fm_alarms` source times are **UTC**
   (local = UTC − 4 h). All other tables are **local EDT** (UTC = local + 4 h). Use a named constant
   `MARKET_UTC_OFFSET_HOURS = -4` with a comment: the dataset window (3–31 Oct 2026) is entirely EDT, since US DST
   ends 1 Nov 2026.
3. **Alarms:** deduplicate (~0.5% duplicates) on (ne_id, probable_cause, specific_problem, event_time_utc), keeping the
   earliest `received_time_utc`. Write removed rows to `nih_silver.fm_alarms_duplicates` (audit). Add
   `arrival_delay_min = received − event`.
4. **Late data:** `pm_*` keep `file_received_ts` and add `arrival_delay_min`. Later tools filter on
   `arrival time ≤ as_of` (what the NOC could have seen).
5. **Gaps:** build the expected grid (cell × 15 min, link × 5 min over the dataset window), anti-join with actuals,
   and write `nih_silver.pm_gaps` (entity_type, entity_id, ts_local, gap_reason_guess). Expect: Vendor B cells
   45 min on 20 Oct, transport 30 min on 25 Oct, about 0.3% random.
6. **Leakage guard:** `inventory_transport_nodes.current_sw_build` is the end-of-period state (after the 31 Oct
   rollback). Rename it to `sw_build_end_of_period` in silver and **never expose it in gold**. Software state comes
   only from `inventory_sw_history` (`effective_to` NULL = still active).
7. **Changes:** resolve `chg_change_targets.target_id` (CSR id, cell id or site id) to `site_id` and `ring_id`.
8. **Tickets / care:** keep `category_reported` as-is (often wrong; never treat it as truth); flag
   `has_serving_site` (15% of care contacts have none).

### Gold (per docs/05_data_plan.md)
- `dim_site`, `dim_cell`, `topology_edges` (CSR ↔ AGG ↔ core, medium, circuit_provider, topology_note).
- `fn_csr_sw_asof(as_of TIMESTAMP)`: a Unity Catalog SQL **table function** returning node_id, site_id, ring_id,
  sw_build, effective_from, change_id valid at `as_of`.
- `fact_cell_kpi_15m`: KPIs **recomputed from counters** (rrc_setup_sr, sess_drop_rate, ho_sr), plus gap flag.
- `fact_site_kpi_15m`: **sum counters first, then divide**. Throughput weighted by DL volume, latency weighted by
  active users; document every formula in comments.
- `fact_transport_5m` and `fact_ring_transport_15m`: ring loss weighted by traffic
  (util_out_pct × shaped_rate_mbps), plus max util, sum queue drops, sum CRC.
- `fact_alarms`, `fact_changes`, `fact_tickets`, `fact_care_contacts`, `fact_dispatches`.
- `fact_events_context`: events with **venue-proximate sites** computed by haversine within a configurable radius
  (`VENUE_RADIUS_KM`, default 3.0; report which sites fall inside), plus weather alerts per zone and hour.
  **Do not** use `nih_eval` to pick venue sites.
- `mart_network_health_15m` (site × 15 min, one wide table for Power BI and the Overview page): site KPIs, CSR uplink
  util/loss/queue drops, active alarm count by severity, open tickets, care contacts, event-in-progress flag,
  weather alert, gap flag, ring_id, lat/lon.
- Gold objects are managed Delta **tables** (not views) for Power BI DirectQuery speed, with `CLUSTER BY` on the
  main keys (e.g. site_id, ts_local) and table and column comments.

### 30_data_quality_eda (analyst notebook, clearly labelled "not for agents")
- **DQ checks** (fail the task on hard failures): row counts silver vs bronze (minus documented dedupes), key
  uniqueness, null rates on keys, timezone sanity (alarm counts by local hour look plausible), gap counts match the
  expected patterns, no future timestamps, gold KPI ranges within 0–100%.
- **EDA:** daily drop rate, PRB and transport loss by ring; busy-hour profile; alarm volume by type.
- **Hero sanity (INC-1016):** for venue-proximate sites on rings **R3 vs R4**, plot loss vs utilisation on
  17 Oct, 28 Oct and 30 Oct evenings. Show that R3 has loss at high util only after 27 Oct and R4 none. Show
  CHG-1027-014 timing and the 7.5.0 footprint from `fn_csr_sw_asof('2026-10-30 19:15')` (expect 12 R3 CSRs plus
  the 2 Northgate pilots).
- **Replay sanity:** signatures visible for INC-1002 (fiber cut LOS, 3 sites), INC-1006 (HO SR ~93% after
  CHG-1012-007), INC-1001 (mains → battery → cells out of service). This analyst notebook **may** join `nih_eval`
  to validate; mark those cells clearly.
- End with a markdown "Findings" cell summarising data issues and confirmations.

### Run (ask before each)
`databricks bundle validate -t dev` → `deploy` → `databricks bundle run nih_transform -t dev`. Show me the DQ summary
and the hero-sanity numbers (R3 vs R4 loss at comparable util for each evening).

### Standards
Coding-standards skill throughout: a markdown header per notebook, step comments, docstrings on helpers, named
constants with source comments, logging, idempotent overwrites, parameterised catalog.

### Finish
Update `docs/03_milestones.md` (M2 ✅, M3 ⏳) and `docs/05_data_plan.md` if anything changed. Commit with my approval:
`feat(databricks): M2-B silver, gold, data-quality and EDA`. Do not push. Reply with the checkpoint format and **stop**.
