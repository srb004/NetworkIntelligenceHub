# 05 · Data plan

Source: `qih_telecom_synthetic_v1/` (read-only). Catalog from env `DATABRICKS_CATALOG` (e.g. `nih_demo`).

## Schemas
| Schema | Content | Who reads |
|---|---|---|
| `nih_bronze` | 18 CSVs as-is (string-safe load, then cast) | pipelines only |
| `nih_reference` | taxonomy, action_catalog, kpi_definitions, query_library, data_dictionary, kv_doc_index | agents, portal |
| `nih_silver` | cleaned, typed, normalised | agents, gold |
| `nih_gold` | analysis-ready views/tables | agents, Power BI, portal |
| `nih_eval` | ground_truth_incidents, replay_scenarios, ticket_labels | **eval harness only** |

## Silver rules
- **Time:** add `ts_utc` and `ts_local` to every time column. `fm_alarms` is UTC → local = UTC − 4 h. All others local (EDT) → UTC = local + 4 h.
- **Duplicates:** fm_alarms ~0.5% duplicates → dedupe on (ne_id, probable_cause, event_time_utc) keeping the earliest `received_time_utc`; keep a `is_duplicate` audit table.
- **Late data:** keep `file_received_ts` / `received_time_utc`; add `arrival_delay_min`. Replay filter uses **arrival time ≤ as_of** for realism (data the NOC would have seen). `pm_cell_15min` has `file_received_ts` in the source, so its replay filter is `file_received_ts_local ≤ as_of`. **`pm_transport_5min` has no `file_received_ts` column in the source** (confirmed directly against the bronze CSV header) — its replay filter falls back to `ts_local ≤ as_of` (no arrival-delay/late-arrival modeling for transport data; M3's as_of-safe tools must apply this distinction per table, not assume every PM table carries an arrival timestamp).
- **Gaps:** flag missing 15-min / 5-min intervals (`is_gap`): Vendor B 45-min gap on 20 Oct, transport 30-min gap on 25 Oct, about 0.3% random.
- **Tickets:** keep `category_reported` (often wrong) – never treat it as truth; `parent_ticket_id` often missing.
- **Software state:** `inventory_transport_nodes.current_sw_build` is the *end-of-period* state (after the rollback) → **leakage risk**. Agents must use `inventory_sw_history` with `effective_from ≤ as_of < effective_to`.

## Gold (first cut)
| Object | Grain | Purpose |
|---|---|---|
| `dim_site` | site | site + ring + CSR + area + weather zone + lat/lon |
| `dim_cell` | cell | cell attributes + site |
| `topology_edges` | link | CSR ↔ AGG ↔ core uplinks, provider circuits, spur/ring notes |
| `csr_sw_asof` (function/view) | node × time | software build valid at any timestamp |
| `fact_cell_kpi_15m` | cell × 15 min | KPIs recomputed from counters + gap flags |
| `fact_site_kpi_15m` | site × 15 min | counter-aggregated site KPIs |
| `fact_transport_5m` | link × 5 min | util, loss, latency, jitter, queue drops, CRC, BFD |
| `fact_ring_transport_15m` | ring × 15 min | ring-level loss vs utilisation (control-group comparisons) |
| `fact_alarms` | alarm | deduped, local and UTC, site/ring joined |
| `fact_changes` | change × target | change window + targets resolved to sites/rings |
| `fact_events_context` | event / weather hour | events with venue sites in range; weather alerts by zone |
| `fact_tickets`, `fact_care_contacts`, `fact_dispatches` | row | impact and field evidence |
| `mart_network_health_15m` | site × 15 min | single wide table for Overview and Power BI |

## Join keys
site_id ↔ cells.site_id ↔ sites.csr_id = transport_nodes.node_id ↔ links.a_node/z_node; ring_id on sites/nodes;
alarms.ne_id/site_id; chg_change_targets.target_id (CSR id, cell id or site id); care_contacts.serving_site_id (15% null);
weather_zone on sites ↔ ctx_weather_hourly; venues lat/lon → nearby sites (distance).
