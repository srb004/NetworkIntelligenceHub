# Tools catalog (M3-A)

Every function below lives in `backend/src/nih/tools/`, is registered in `nih.tools.registry`, takes
an `as_of` (naive local datetime, except where noted) and a `backend: DataBackend | None = None`
(defaults to `nih.data.factory.get_backend()`), and returns a `nih.tools.evidence.ToolResult`
(`evidence: list[Evidence]`, `warnings: list[str]`). No tool ever raises for "no data found" — it
returns an empty result with a warning; `QueryNotAllowedError`/`LeakageGuardError` always propagate.
Full leakage rules live in `nih.tools.asof`; see `docs/05_data_plan.md` for the source table.

## network.py — RAN KPIs

### `get_site_kpis(site_ids, as_of, window=None)`
- **Purpose:** site-level RAN KPIs (RRC setup success, drop rate, handover success, throughput,
  latency, PRB utilisation), counter-aggregated across every cell at each site.
- **as_of rule:** `pm_cell_15min` — `ts_local <= as_of AND file_received_ts_local <= as_of`.
- **Sample:** `get_site_kpis(["MKC021"], datetime(2026,10,30,19,15))` →
  `"1 site(s): max drop rate 5.00% at max PRB util 90.0% over 18:15-19:15"`.

### `get_cell_kpis(as_of, cell_ids=None, site_ids=None, window=None)`
- **Purpose:** the same KPIs at individual-cell grain (exactly one of `cell_ids`/`site_ids`).
- **as_of rule:** same as `get_site_kpis` (no aggregation).

### `get_kpi_baseline(site_ids, as_of, compare_to="same_hour_prev_week"|"prev_event", window_hours=1.0)`
- **Purpose:** compares current site KPIs to a 7-days-earlier baseline, or to the most recent
  fully-completed event at these sites before `as_of`.
- **as_of rule:** both windows are `pm_cell_15min`-filtered as above (the baseline window is always
  earlier, by construction).
- **Returns:** two `Evidence` items ("current", "baseline").

## transport.py — Transport (CSR/link) KPIs

### `get_csr_transport(node_ids, as_of, window=None)`
- **Purpose:** max/p95 utilisation and loss per CSR/link.
- **as_of rule:** `fact_transport_5m` — `ts_local <= as_of` (no arrival column).

### `compare_rings(ring_a, ring_b, as_of, window=None, util_band_pp=10.0)`
- **Purpose:** the hero's control-group argument — mean loss on two rings restricted to each ring's
  own high-utilisation band, so "same load, different loss" points at a router/software cause, not
  capacity. Always queries CSR-grain `fact_transport_5m`, never the traffic-weighted
  `fact_ring_transport_15m`.
- **as_of rule:** same as `get_csr_transport`.
- **Sample (real data, hero `as_of`):** R3 mean loss 2.93% at util ≥91.2% vs R4 mean loss 0.01% at
  util ≥85.4% → R3 evidence `verdict="supports"`.

### `utilisation_history(node_ids, as_of, window)`
- **Purpose:** raw 5-min time series for CSRs over an arbitrary (possibly historical) window — "did
  this CSR carry this load before, and with what loss?".
- **as_of rule:** same as `get_csr_transport`; `window` itself may be entirely in the past.
- **Sample (real data):** R3 venue CSRs on 17 Oct 18:00-23:00 → max util 83-97% (varies by node set),
  max loss <0.1% (pre-upgrade baseline, confirmed in integration tests).

## alarms.py — Fault management

### `get_active_alarms(as_of, site_ids=None, ring_id=None)`
- **Purpose:** alarms raised at/before `as_of` and not yet cleared as of `as_of`.
- **as_of rule:** `fact_alarms` (UTC-native) — `received_time_utc <= as_of_utc`; active additionally
  requires `cleared_time_utc IS NULL OR cleared_time_utc > as_of_utc`; `cleared_time_*` is nulled out
  post-fetch when the alarm does clear, just after `as_of`.

### `alarm_storm_summary(as_of, window=None, site_ids=None, ring_id=None)`
- **Purpose:** counts grouped by `(specific_problem, perceived_severity, maintenance_flag)` —
  distinguishes a real fault from noise.
- **as_of rule:** same visibility filter as `get_active_alarms`, no active-only restriction.

## changes.py — Change management & software state

### `get_sw_footprint(sw_build, as_of)`
- **Purpose:** every CSR currently on `sw_build` — Q01, the hero's blast-radius check.
- **as_of rule:** `inventory_sw_history` joined to `inventory_transport_nodes` (`node_type='CSR'`),
  `effective_from_local <= as_of AND (effective_to_local IS NULL OR effective_to_local > as_of)` —
  the portable reimplementation of `nih_gold.fn_csr_sw_asof`. Never selects
  `sw_build_end_of_period`.
- **Sample (real data, hero `as_of`):** `"7.5.0"` → exactly 14 CSRs (`CSR-MKC021`-`032` +
  `CSR-MKC009`/`010`).

### `get_sw_state(node_ids, as_of)`
- **Purpose:** the active build on specific CSRs at a point in time.
- **as_of rule:** same as `get_sw_footprint`.
- **Sample (real data):** `get_sw_state(["CSR-MKC021"], 2026-10-30 19:15)` → `"7.5.0"`;
  `get_sw_state(["CSR-MKC021"], 2026-10-31 04:00)` → `"7.4.2"` (rollback visible after the fact).

### `get_recent_changes(as_of, site_ids=None, ring_ids=None, lookback_days=7)`
- **Purpose:** changes started or merely planned on these sites/rings within the lookback window —
  Q02, "what changed before this started?".
- **as_of rule:** `fact_changes` — `actual_start_local <= as_of OR (actual_start_local IS NULL AND
  planned_start_local <= as_of)`; a still-future `planned_start` excludes the row entirely (not shown
  as "planned"); `actual_end_local`/`status` masked if `actual_end_local > as_of`.
- **Sample (real data, hero `as_of`, R3, 7-day lookback):** includes `CHG-1027-014`; excludes
  `CHG-1030-E01` (21:20 same night) and `CHG-1031-E02` (next day).

## topology.py — Topology & action preconditions

### `get_ring_members(ring_id, as_of)`
- **Purpose:** every site on a ring, each enriched with its CSR's current software build.
- **as_of rule:** site/ring membership is static (always visible); the enrichment uses
  `get_sw_state`'s rule.

### `get_site_context(site_id, as_of)`
- **Purpose:** a site's ring, CSR (+ build), uplink topology, circuit provider, weather zone, power
  backup — general orientation at the start of an investigation.
- **as_of rule:** static site/topology data always visible; CSR build enrichment as above.

### `get_neighbors_with_headroom(as_of, cell_id=None, site_id=None)`
- **Purpose:** directly evaluates all three `ACT-STEER-01` preconditions (`action_catalog.csv`) for a
  cell's (or a site's cells') RAN neighbours in one call: neighbour PRB utilisation, the neighbour's
  serving CSR's backhaul utilisation, and any open transport alarm on that CSR.
- **as_of rule:** PRB via `get_cell_kpis`' rule; backhaul via `get_csr_transport`'s rule; alarms via
  `get_active_alarms`'s rule.
- **Sample:** hero-shaped fixture (same-ring neighbour at 95% PRB, 92% backhaul util, open transport
  alarm) → `has_headroom=False`, `verdict="supports"` (i.e. supports rejecting steering).

## context.py — Events, weather, power

### `get_events(as_of, window=None, site_id=None, ring_id=None)`
- **Purpose:** venue-proximate events overlapping a window — Q06, "is there an event at the arena
  tonight?".
- **as_of rule:** the event calendar (`fact_events_context`) has **no** as_of row filter — scheduled
  or past, it is always visible.

### `get_weather_alerts(as_of, window=None, weather_zone=None, site_id=None)`
- **Purpose:** observed weather alerts (storms, high wind) in a zone — Q07.
- **as_of rule:** `ctx_weather_hourly` — `ts_local <= as_of` (this dataset has no separate
  forecast table; the observed-actuals table is the only weather source and is fully as_of-gated).

### `get_power_status(site_id, as_of)`
- **Purpose:** a site's power backup type plus any active `SITE_POWER`-type alarm.
- **as_of rule:** backup type is static; alarm visibility is `get_active_alarms`'s rule, scoped to
  `ne_type='SITE_POWER'` (confirmed vocabulary against the raw `fm_alarms.csv`).

## impact.py — Customer impact

### `get_tickets(as_of, site_ids=None, ring_id=None, window=None)`
- **Purpose:** trouble tickets visible at `as_of` — Q12 — with future resolution masked and work
  notes trimmed to what was actually known by then. This is the tool the hero's "no KI-7712 leak
  before 00:40 on 31 Oct" check runs against.
- **as_of rule:** `fact_tickets` — `created_ts_local <= as_of`; if resolved/closed after `as_of`,
  `status` → `"Open"`, `resolution_code`/`resolved_ts_*`/`closed_ts_*`/`parent_ticket_id` → `None`;
  `work_notes` trimmed line-by-line to each line's reconstructed real timestamp (bare `"HH:MM ..."`
  lines inherit the previous line's calendar day; an explicit `"Mon DD HH:MM ..."` line both dates
  itself and updates the day for every later line) `<= as_of`, kept whole only if the ticket closed
  before `as_of`.
- **Sample (real data, hero `as_of`, R3):** 19 tickets visible, none contain "7712" in title,
  description, or trimmed work notes; at `as_of = 2026-10-31 04:00` the same ticket's notes include
  the vendor-TAC KI-7712 line.

### `get_care_contacts(as_of, site_ids=None, ring_id=None, window=None)`
- **Purpose:** customer-care contact counts by `(serving_site_id, category)` — Q11.
- **as_of rule:** `fact_care_contacts` — `contact_ts_local <= as_of`.

### `get_dispatches(as_of, site_id=None, ticket_id=None)`
- **Purpose:** field dispatch records — Q14.
- **as_of rule:** `fact_dispatches` — `dispatched_ts_local <= as_of`; `arrived_ts_*` masked if
  `arrived_ts_local > as_of`; `completed_ts_*`/`outcome`/`parts_replaced`/`tech_notes` masked if
  `completed_ts_local > as_of` (those fields are only known once work is actually completed).

## registry.py

`list_tools()`/`get_tool(name)` expose every function above as a `ToolSpec(name, description,
args_model, handler)` for M5's LangGraph/LangChain tool-calling — nothing here changes tool
behaviour, it only describes what already exists.
