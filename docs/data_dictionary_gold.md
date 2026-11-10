# Data dictionary — silver & gold (M2-B)

Source of truth for every table/function created by `databricks/notebooks/10_silver_inventory.py`
through `30_data_quality_eda.py`. Pairs with `qih_telecom_synthetic_v1/reference/data_dictionary.csv`
(bronze/reference) — this file covers `nih_silver` and `nih_gold` only.

Conventions used throughout: every time column comes as a `_local`/`_utc` pair (except
`fm_alarms`'s raw columns, which are already UTC-suffixed, and `pm_cell_15min`/`pm_transport_5min`/
`ctx_weather_hourly`'s `ts_local`, which keeps its bare name alongside an added `ts_utc`).
`MARKET_UTC_OFFSET_HOURS = -4` (local = utc − 4h) for everything except `fm_alarms` (source is UTC).

## `nih_silver`

### `inventory_sites`
- **Grain:** 1 row per site. **Key:** `site_id`.
- **Derived from:** `nih_bronze.inventory_sites`, cast only (`latitude`/`longitude` double,
  `commissioned_year` int). No dedup/filtering.
- **Columns:** `site_id, site_name, market_id, ring_id, area_name, latitude, longitude,
  structure_type, site_class, weather_zone, power_backup, csr_id, commissioned_year`.

### `inventory_cells`
- **Grain:** 1 row per cell. **Key:** `cell_id`.
- **Derived from:** `nih_bronze.inventory_cells`, cast (`azimuth_deg`, `bandwidth_mhz` int).
- **Columns:** `cell_id, site_id, sector, azimuth_deg, technology, nr_mode, band, bandwidth_mhz,
  ran_vendor, radio_model, hw_generation, ran_sw_release, admin_state`.

### `inventory_transport_nodes`
- **Grain:** 1 row per transport node (50 `CSR` + 5 `AGG`). **Key:** `node_id`.
- **Derived from:** `nih_bronze.inventory_transport_nodes`, no casts needed.
- **Columns:** `node_id, node_type, site_id (NULL for AGG), ring_id, vendor, model,
  sw_build_end_of_period`.
- **Leakage guard:** `sw_build_end_of_period` (renamed from bronze's `current_sw_build`) is the
  router's *end-of-period* software state (i.e. after the 31 Oct CHG-1027-014 rollback). **Never
  exposed in any gold table.** Point-in-time software state comes only from `inventory_sw_history`
  via `nih_gold.fn_csr_sw_asof`.

### `inventory_transport_links`
- **Grain:** 1 row per link. **Key:** `link_id`.
- **Derived from:** `nih_bronze.inventory_transport_links`, cast (`port_speed_mbps`,
  `shaped_rate_mbps` int).
- **Columns:** `link_id, link_type, a_node, a_port, z_node, z_port, medium, port_speed_mbps,
  shaped_rate_mbps, circuit_id, circuit_provider, topology_note`.

### `inventory_sw_history`
- **Grain:** 1 row per node per software-build period. **Key:** `(node_id, effective_from_local)`.
- **Derived from:** `nih_bronze.inventory_sw_history`, cast to timestamp, then split into
  `effective_from_local/_utc` and `effective_to_local/_utc` (`effective_to_* IS NULL` = still
  active). The one table `fn_csr_sw_asof` is built on.
- **Columns:** `node_id, sw_build, change_id, effective_from_local, effective_from_utc,
  effective_to_local, effective_to_utc`.

### `inventory_vendors`
- **Grain:** 1 row per vendor/provider. **Key:** `vendor_id`. **Derived from:** bronze, no casts.
- **Columns:** `vendor_id, vendor_type, supplies, footprint`.

### `inventory_cell_neighbors`
- **Grain:** 1 row per (source cell, target cell) neighbor relation. **Key:**
  `(source_cell_id, target_cell_id)`.
- **Derived from:** bronze, cast (`distance_km` double, `avg_daily_ho_att` int).
- **Columns:** `source_cell_id, target_cell_id, distance_km, relation_type, avg_daily_ho_att`.

### `pm_cell_15min`
- **Grain:** 1 row per cell per 15-min interval (sparse — only intervals that arrived; see
  `pm_gaps` for what's missing). **Key:** `(cell_id, ts_local)`.
- **Derived from:** `nih_bronze.pm_cell_15min`, cast per dictionary dtypes; `ts_utc` added
  alongside `ts_local`; `file_received_ts` split into `_local`/`_utc`; `arrival_delay_min =
  file_received_ts − ts_local` (minutes) added for replay-safe "what the NOC could see" filtering.
- **Columns:** `ts_local, ts_utc, cell_id, site_id, technology, rrc_conn_att, rrc_conn_succ,
  rrc_setup_sr_pct, sess_rel_total, sess_rel_abnormal, sess_drop_rate_pct, prb_util_dl_pct,
  dl_volume_gb, avg_active_users, dl_user_thp_mbps, user_plane_latency_ms, ho_att, ho_succ,
  ho_sr_pct, ul_noise_rise_db, cell_avail_pct, file_received_ts_local, file_received_ts_utc,
  arrival_delay_min`.

### `pm_transport_5min`
- **Grain:** 1 row per link per 5-min interval (sparse). **Key:** `(link_id, ts_local)`.
- **Derived from:** `nih_bronze.pm_transport_5min`, cast; `ts_utc` added. **No
  `arrival_delay_min`** — the source has no `file_received_ts` column (confirmed directly against
  the bronze CSV header), unlike `pm_cell_15min`.
- **Columns:** `ts_local, ts_utc, link_id, node_id, oper_status, util_out_pct, latency_ms,
  jitter_ms, loss_pct, out_queue_drops, in_crc_errors, bfd_flaps`.

### `pm_gaps`
- **Grain:** 1 row per missing expected interval. **Key:** `(entity_type, entity_id, ts_local)`.
- **Derived from:** anti-join of `expected_time_grid` (cell×15min / link×5min over 3–31 Oct 2026)
  against `pm_cell_15min`/`pm_transport_5min`, built in `11_silver_pm.py`.
- **Columns:** `entity_type ("cell"|"link"), entity_id, ts_local, gap_reason_guess
  ("vendor_b_ems_outage" | "transport_collector_outage" | "random")`. The two named reasons are
  time-window heuristics (confirmed windows: cells 2026-10-20 03:00–03:30; links 2026-10-25
  02:00–02:25), not an entity-aware classification — a coincidental random gap inside one of those
  windows would be mislabeled, which is acceptable for a "guess" field used for human review.

### `fm_alarms`
- **Grain:** 1 row per deduped alarm. **Key:** `alarm_id`.
- **Derived from:** `nih_bronze.fm_alarms`, cast, deduped on `(ne_id, managed_object,
  probable_cause, specific_problem, event_time_utc)` keeping the earliest `received_time_utc`
  (`managed_object` is in the key because one `ne_id` can raise several genuinely distinct
  simultaneous alarms against different managed objects — confirmed duplicate rate with this key
  is 6/1,198 ≈ 0.5%, matching the README); `_local` added for each `_utc` time column (source is
  already UTC); `arrival_delay_min = received_time_utc − event_time_utc`.
- **Columns:** `alarm_id, event_time_utc, event_time_local, cleared_time_utc, cleared_time_local,
  received_time_utc, received_time_local, ne_type, ne_id, site_id, managed_object, event_type,
  probable_cause, specific_problem, perceived_severity, additional_text, maintenance_flag,
  ack_state, correlated_ticket_id, arrival_delay_min`.

### `fm_alarms_duplicates`
- **Grain:** 1 row per removed duplicate alarm. **Key:** `alarm_id`.
- **Derived from:** the dedup losers from the `fm_alarms` build, plus `kept_alarm_id` pointing at
  the alarm actually kept (audit trail, never queried by agents).
- **Columns:** same as `fm_alarms` plus `kept_alarm_id`.

### `tt_tickets`
- **Grain:** 1 row per ticket. **Key:** `ticket_id`.
- **Derived from:** bronze, cast; `_utc` added for each already-`_local`-suffixed time column.
  `category_reported` and `parent_ticket_id` are kept exactly as typed by the reporting engineer —
  **never reinterpreted as ground truth** (often wrong / often missing, by design).
- **Columns:** `ticket_id, created_ts_local, created_ts_utc, source, priority, status, title,
  description, category_reported, work_notes, site_id, ne_id, assigned_group, created_by,
  parent_ticket_id, related_change_id, resolution_code, resolved_ts_local, resolved_ts_utc,
  closed_ts_local, closed_ts_utc`.

### `chg_changes`
- **Grain:** 1 row per change. **Key:** `change_id`.
- **Derived from:** bronze, cast (`target_count` int; 4 bare time columns split into `_local`/`_utc`).
- **Columns:** `change_id, change_type, domain, summary, description, risk, status,
  implementer_group, approver_group, mop_doc_id, rollback_plan, target_count,
  planned_start_local/_utc, planned_end_local/_utc, actual_start_local/_utc, actual_end_local/_utc`.

### `chg_change_targets`
- **Grain:** 1 row per (change, target). **Key:** `(change_id, target_id)`.
- **Derived from:** bronze + resolution of `target_id` to `site_id`/`ring_id`. Three
  `target_type` values exist (confirmed in the bronze CSV): `CSR` (target_id is a transport
  `node_id`), `SITE` (target_id is already a `site_id`), `CELL` (target_id is a `cell_id`).
- **Columns:** `change_id, target_type, target_id, site_id, ring_id`.

### `fo_dispatches`
- **Grain:** 1 row per dispatch. **Key:** `dispatch_id`.
- **Derived from:** bronze, cast; 3 bare time columns split into `_local`/`_utc`.
- **Columns:** `dispatch_id, ticket_id, site_id, work_type, action_taken, parts_replaced, outcome,
  tech_notes, dispatched_ts_local/_utc, arrived_ts_local/_utc, completed_ts_local/_utc`.

### `care_contacts`
- **Grain:** 1 row per care contact. **Key:** `contact_id`.
- **Derived from:** bronze, cast; `_utc` added alongside `contact_ts_local`; `has_serving_site =
  serving_site_id IS NOT NULL` added (documented ~15% false).
- **Columns:** `contact_id, contact_ts_local, contact_ts_utc, channel, serving_site_id,
  serving_cell_id, category, verbatim, device_type, has_serving_site`.

### `ctx_venues`
- **Grain:** 1 row per venue. **Key:** `venue_id`.
- **Columns:** `venue_id, venue_name, venue_type, capacity, latitude, longitude`.

### `ctx_events`
- **Grain:** 1 row per event. **Key:** `event_id`.
- **Derived from:** bronze, cast; `_utc` added alongside each already-`_local`-suffixed time column.
- **Columns:** `event_id, venue_id, event_type, event_name, expected_attendance,
  actual_attendance, doors_open_local/_utc, start_local/_utc, end_local/_utc`.

### `ctx_weather_hourly`
- **Grain:** 1 row per weather zone per hour. **Key:** `(weather_zone, ts_local)`.
- **Derived from:** bronze, cast; `ts_utc` added alongside `ts_local`.
- **Columns:** `weather_zone, ts_local, ts_utc, temp_f, precip_in, wind_mph, gust_mph, active_alert`.

## `nih_gold`

### `dim_site`
- **Grain:** 1 row per site. **Key:** `site_id`. **Derived from:** `nih_silver.inventory_sites`,
  unchanged (same columns).

### `dim_cell`
- **Grain:** 1 row per cell. **Key:** `cell_id`.
- **Derived from:** `nih_silver.inventory_cells` + `ring_id`/`site_name` joined from `dim_site`.
- **Columns:** all of `inventory_cells` plus `site_name, ring_id`.

### `topology_edges`
- **Grain:** 1 row per transport link. **Key:** `link_id`.
- **Derived from:** `nih_silver.inventory_transport_links` + node-type/site/ring lookups on both
  ends from `inventory_transport_nodes`. `z_node_type` defaults to `'CORE'` when the far-end node
  isn't itself a row in `inventory_transport_nodes` (the off-network `CORE-PE-0x` PEs that ring
  aggregation uplinks terminate on).
- **Columns:** `link_id, link_type, a_node, a_node_type, a_site_id, z_node, z_node_type,
  z_site_id, ring_id, medium, port_speed_mbps, shaped_rate_mbps, circuit_id, circuit_provider,
  topology_note`.

### `fn_csr_sw_asof(as_of TIMESTAMP)`
- Unity Catalog SQL table function. **Grain of result:** 1 row per CSR node whose software build
  was active at `as_of`.
- **Derived from:** `nih_silver.inventory_sw_history` joined to `inventory_transport_nodes`
  (filtered `node_type = 'CSR'`), `WHERE effective_from_local <= as_of AND (effective_to_local IS
  NULL OR effective_to_local > as_of)`. Never reads `sw_build_end_of_period`.
- **Returns:** `node_id, site_id, ring_id, sw_build, effective_from, change_id`.

### `fact_cell_kpi_15m`
- **Grain:** 1 row per cell per 15-min interval, **dense** (every expected interval has a row).
  **Key:** `(cell_id, ts_local)`.
- **Derived from:** `expected_time_grid` (cell × 15-min) left-joined to `pm_cell_15min` and to
  `pm_gaps` for `is_gap`. `rrc_setup_sr_pct`, `sess_drop_rate_pct`, `ho_sr_pct` are **recomputed**
  from the underlying counters (never trusted from the bronze/silver pct columns).
- **Columns:** `cell_id, ts_local, site_id, technology, rrc_conn_att, rrc_conn_succ,
  rrc_setup_sr_pct, sess_rel_total, sess_rel_abnormal, sess_drop_rate_pct, prb_util_dl_pct,
  dl_volume_gb, avg_active_users, dl_user_thp_mbps, user_plane_latency_ms, ho_att, ho_succ,
  ho_sr_pct, ul_noise_rise_db, cell_avail_pct, is_gap`.

### `fact_site_kpi_15m`
- **Grain:** 1 row per site per 15-min interval, dense (every site has ≥1 cell).
  **Key:** `(site_id, ts_local)`.
- **Derived from:** `fact_cell_kpi_15m` aggregated to site level — rate KPIs via sum-counters-then-
  divide; `dl_user_thp_mbps` weighted by `dl_volume_gb`; `user_plane_latency_ms` weighted by
  `avg_active_users`; `is_gap` = true if any underlying cell interval is a gap.
- **Columns:** `site_id, ts_local, rrc_conn_succ, rrc_conn_att, rrc_setup_sr_pct,
  sess_rel_abnormal, sess_rel_total, sess_drop_rate_pct, ho_succ, ho_att, ho_sr_pct,
  dl_user_thp_mbps, user_plane_latency_ms, dl_volume_gb, prb_util_dl_pct, avg_active_users, is_gap`.

### `fact_transport_5m`
- **Grain:** 1 row per link per 5-min interval, dense. **Key:** `(link_id, ts_local)`.
- **Derived from:** `expected_time_grid` (link × 5-min) left-joined to `pm_transport_5min` and to
  `pm_gaps` for `is_gap`. Measures carried through as-is — `loss_pct`/`util_out_pct` are already
  ratios in the source, with no separate counter to recompute them from.
- **Columns:** `link_id, ts_local, ring_id, node_id, oper_status, util_out_pct, latency_ms,
  jitter_ms, loss_pct, out_queue_drops, in_crc_errors, bfd_flaps, is_gap`.

### `fact_ring_transport_15m`
- **Grain:** 1 row per ring per 15-min interval **with actual data** (sparse — a ring-wide gap,
  e.g. the 25 Oct collector outage, produces no row for that bucket). **Key:** `(ring_id, ts_local)`.
- **Derived from:** `pm_transport_5min` joined to `topology_edges` for `ring_id`/`shaped_rate_mbps`,
  bucketed to 15 min. `loss_pct` is weighted by traffic (`util_out_pct × shaped_rate_mbps`, a
  traffic proxy) across every link on the ring in that bucket — never a plain average of
  per-link percentages.
- **Columns:** `ring_id, ts_local, loss_pct, max_util_out_pct, out_queue_drops, in_crc_errors`.
- **⚠️ Traffic-weighted — dilutes single-CSR faults.** `loss_pct` is a ring-wide average weighted
  by every link's traffic, so one CSR with a severe fault (e.g. ~4% loss) sitting on a ring with
  4-5 other healthy CSRs shows up here as a much smaller ring-level number (confirmed: 30 Oct
  primary scenario evening ring-level `loss_pct` averages ~0.42%, while the single affected venue-proximate
  R3 CSR peaks near 4% at 5-min grain — see `30_data_quality_eda.py`'s per-CSR venue-proximate
  check). **Agents and tools needing fault evidence for a specific CSR must query
  `fact_transport_5m` (or `fact_cell_kpi_15m`/`fact_site_kpi_15m`) at the link/site grain, never
  infer single-CSR severity from this ring-level mart.**

### `fact_alarms`
- **Grain:** 1 row per deduped alarm. **Key:** `alarm_id`.
- **Derived from:** `nih_silver.fm_alarms` + `ring_id` joined from `dim_site`.
- **Columns:** all of `fm_alarms` plus `ring_id`.

### `fact_changes`
- **Grain:** 1 row per (change, target). **Key:** `(change_id, target_id)`.
- **Derived from:** `nih_silver.chg_change_targets` joined to `chg_changes` (inner, on
  `change_id`) — `site_id`/`ring_id` already resolved in silver.
- **Columns:** all of `chg_change_targets` plus all of `chg_changes` (minus the duplicated
  `change_id` join key).

### `fact_tickets` / `fact_care_contacts` / `fact_dispatches`
- **Grain:** 1 row per ticket / care contact / dispatch (unchanged from silver).
- **Derived from:** the corresponding silver table + `ring_id` joined from `dim_site` (on
  `site_id` for tickets/dispatches, on `serving_site_id` for care contacts — null ring_id for the
  ~15% of contacts with no serving site, by design).

### `fact_events_context`
- **Grain:** 1 row per (event, venue-proximate site). **Key:** `(event_id, site_id)`.
- **Derived from:** `nih_silver.ctx_events` joined to `ctx_venues`, cross-joined to `dim_site` and
  filtered to `haversine_km(venue, site) <= VENUE_RADIUS_KM` (3.0 km default, defined in
  `21_gold_facts.py`); `weather_alert_during_event` is any non-blank `active_alert` in the site's
  `weather_zone` during the event's local hour window. **Never uses `nih_eval`** to pick
  venue-proximate sites — purely a geometric (haversine) computation.
- **Columns:** `event_id, venue_id, event_type, event_name, expected_attendance,
  actual_attendance, doors_open_local/_utc, start_local/_utc, end_local/_utc, venue_name,
  venue_type, capacity, venue_lat, venue_lon, site_id, site_lat, site_lon, ring_id, distance_km,
  weather_alert_during_event`.

### `mart_network_health_15m`
- **Grain:** 1 row per site per 15-min interval, dense. **Key:** `(site_id, ts_local)`.
- **Derived from:** `fact_site_kpi_15m` (backbone) left-joined to: `fact_transport_5m` bucketed to
  15 min for the site's own CSR uplink; active alarm counts by severity from `fact_alarms`
  (overlap join); open ticket count from `fact_tickets` (overlap join); care contact count from
  `fact_care_contacts` (interval join); event-in-progress flag from `fact_events_context` (overlap
  join); weather alert from `ctx_weather_hourly` (zone + hour); `ring_id`/`latitude`/`longitude`
  from `dim_site`. `gap_flag` = the site KPI gap OR the CSR uplink gap.
- **Columns:** `site_id, ts_local, ring_id, latitude, longitude, rrc_setup_sr_pct,
  sess_drop_rate_pct, ho_sr_pct, dl_user_thp_mbps, user_plane_latency_ms, dl_volume_gb,
  prb_util_dl_pct, avg_active_users, csr_uplink_util_pct, csr_uplink_loss_pct,
  csr_uplink_queue_drops, alarm_count_critical, alarm_count_major, alarm_count_minor,
  alarm_count_warning, alarm_count_total, open_ticket_count, care_contact_count,
  event_in_progress, weather_alert, gap_flag`.
