# Tools catalog (M3-A + M3-B + M4)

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
- **Purpose:** the primary scenario's control-group argument — mean loss on two rings restricted to each ring's
  own high-utilisation band, so "same load, different loss" points at a router/software cause, not
  capacity. Always queries CSR-grain `fact_transport_5m`, never the traffic-weighted
  `fact_ring_transport_15m`.
- **as_of rule:** same as `get_csr_transport`.
- **Sample (real data, primary scenario `as_of`):** R3 mean loss 2.93% at util ≥91.2% vs R4 mean loss 0.01% at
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

### `get_core_alarms(as_of, backend=None)`
- **Purpose:** alarms on core-domain network elements (`ne_type='CORE'`, e.g. an AMF pool) —
  these have `site_id`/`ring_id` both `NULL`, so unlike every other alarm tool this never takes a
  site/ring filter. Use once `detect.py`'s `group_incidents` flags a `scope="market"` candidate
  incident, to find the core-domain root cause behind it.
- **as_of rule:** same visibility filter as `get_active_alarms`, unscoped.
- **Sample (real data):** `get_core_alarms(2026-10-19 09:00)` → 1 active alarm, `AMF-POOL1-02`
  "Processing overload" (confirmed the root cause behind INC-1010's market-wide RRC-setup-success
  drop).

## changes.py — Change management & software state

### `get_sw_footprint(sw_build, as_of)`
- **Purpose:** every CSR currently on `sw_build` — Q01, the primary scenario's blast-radius check.
- **as_of rule:** `inventory_sw_history` joined to `inventory_transport_nodes` (`node_type='CSR'`),
  `effective_from_local <= as_of AND (effective_to_local IS NULL OR effective_to_local > as_of)` —
  the portable reimplementation of `nih_gold.fn_csr_sw_asof`. Never selects
  `sw_build_end_of_period`.
- **Sample (real data, primary scenario `as_of`):** `"7.5.0"` → exactly 14 CSRs (`CSR-MKC021`-`032` +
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
- **Sample (real data, primary scenario `as_of`, R3, 7-day lookback):** includes `CHG-1027-014`; excludes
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
- **Sample:** primary-scenario-shaped fixture (same-ring neighbour at 95% PRB, 92% backhaul util, open transport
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
  notes trimmed to what was actually known by then. This is the tool the primary scenario's "no KI-7712 leak
  before 00:40 on 31 Oct" check runs against.
- **as_of rule:** `fact_tickets` — `created_ts_local <= as_of`; if resolved/closed after `as_of`,
  `status` → `"Open"`, `resolution_code`/`resolved_ts_*`/`closed_ts_*`/`parent_ticket_id` → `None`;
  `work_notes` trimmed line-by-line to each line's reconstructed real timestamp (bare `"HH:MM ..."`
  lines inherit the previous line's calendar day; an explicit `"Mon DD HH:MM ..."` line both dates
  itself and updates the day for every later line) `<= as_of`, kept whole only if the ticket closed
  before `as_of`.
- **Sample (real data, primary scenario `as_of`, R3):** 19 tickets visible, none contain "7712" in title,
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

## query_library.py — "Ask the Network" (Q01-Q20)

The **only** SQL surface the natural-language "Ask the Network" feature may run: 20 fixed templates
(`tools/queries/query_library.yaml`), ported from `reference/query_library.csv` against gold/silver
logical table names, each with a pydantic-validated typed param set (unknown/wrong-type params are
rejected with a clear error) and the same `as_of`-safety rules as every M3-A tool (via a small
dispatch table into `tools/asof.py`).

### `run_query_template(query_id, params, as_of, backend=None) -> ToolResult`
- **Purpose:** validate `params` against the named template's schema, bind, run through the read-only
  guard, and return cited `Evidence` (`query_id` set on each item) plus a rendered summary.
- **as_of rule:** per-template, declared in the YAML (`cell_pm`, `transport_pm`, `alarms`, `tickets`,
  `changes`, `sw_history_h`, `weather_observed`, `care_contacts_event`, `dispatches_event`) — same
  underlying `asof.py` functions as every M3-A tool, never a new rule.
- **Sample (real data, primary scenario `as_of`):** `Q01` (`build="7.5.0"`) → 14 CSRs; `Q04` (compare R3 vs R4) →
  R3 loss ≫ R4; `Q13` (R3 ring members) → ≥12 R3 sites; `Q10` (`MKC021-AN` neighbours) → includes
  `MKC025-AN`/`MKC027-AN` with backhaul util; `Q02` (R3 recent changes) → `CHG-1027-014` present,
  `CHG-1030-E01`/`CHG-1031-E02` absent; `Q15` (17-Oct high-util rings) → max loss < 0.1%.

### `list_query_templates() -> list[dict]`
- **Purpose:** `id`/`question`/`description`/params for M5's router and M9's "Ask the Network" UI.
- Each template is also registered individually in `nih.tools.registry` (`Q01`..`Q20`), generated
  directly from the YAML so the registry can never drift from the approved template set.

## actions.py — Action-precondition checker

The demo's core safety story: whether a catalogued action (`reference/action_catalog.csv`) is
eligible is a deterministic, named, testable check — never an LLM's opinion.

### `check_action(action_id, targets, as_of, backend=None) -> ActionAssessment`
- **Purpose:** runs the one `_check_<action_id>` function for `action_id` against `targets`
  (`ActionTargets`: `cell_ids`/`site_ids`/`node_ids`/`link_ids`/`source_cell_id`), reusing M3-A tools
  for every underlying fact (never duplicating their SQL). Returns `eligible`, every named
  `PreconditionCheck` (`rule_text`, `observed_value`, `threshold`, `passed`, `evidence_id`),
  `warnings`/`info` (non-blocking context), and the catalog's `risk_tier`/`approval_required`/
  `blast_radius_limit`/`verification`/`rollback`.
- **Rules implemented:** `ACT-STEER-01` (target-neighbour PRB < 70%, target-site backhaul < 60%, no
  open transport alarm, blast radius ≤ 6 cells; always reports a ring/build-sharing `info` note),
  `ACT-CSR-RB-01` (a closed prior build exists per target node, batch ≤ 12, a peak-hour `warning` if
  `as_of` is in the 17-23h busy window **and** impact is still ongoing), `ACT-CSR-QOS-01` (every
  target on build `7.5.0`, batch ≤ 12), `ACT-RAN-REVERT-01`, `ACT-GEN-01`, `ACT-PROV-TKT-01`,
  `ACT-CELL-RST-01`, `ACT-DISPATCH-01`, `ACT-CORE-ESC-01`, `ACT-CAP-TEMP-01`, `ACT-MONITOR-01`
  (always eligible, no checks — the harmless fallback).
- **Sample (real data, RS-02, 30-Oct 21:15, steering `MKC021-AN`→`MKC025-AN`/`MKC027-AN`):** **not
  eligible** — PRB 96.56% (fail, threshold 70%), backhaul 104.36% (fail, threshold 60%), 3 open
  transport alarms (fail), blast radius 2/6 (pass); `info`: "shares ring: True, shares build: True".
- **Sample (real data, primary scenario `as_of`, 12 R3 CSRs):** `ACT-CSR-RB-01` eligible with a busy-hour warning
  (impact ongoing in the 17-23h window); `ACT-CSR-QOS-01` eligible (all build `7.5.0`).

### `rank_actions(root_cause_l3, targets, as_of, backend=None) -> list[ActionAssessment]`
- **Purpose:** assesses every plausible candidate action for a taxonomy L3 failure mode (via a small,
  ground-truth-derived `_L3_TO_CANDIDATE_ACTIONS` map), ordered `(not eligible, risk_tier)` ascending.
- **Scope boundary:** ranks *eligible* candidates for a human/M5 arbiter — it does not itself decide
  "monitor vs. roll back" by severity (two ground-truth incidents share the identical L3 "Software
  defect - QoS/queuing" but different correct actions by severity; only a severity-aware caller can
  resolve that).

## detect.py — Anomaly / candidate-incident detection

Turns raw KPI drift into something worth investigating, before a root cause is known.

### `detect_anomalies(as_of, lookback_minutes=60, backend=None) -> list[Anomaly]`
- **Purpose:** compares every site/cell/CSR's current KPIs against absolute health thresholds *and* a
  same-hour-of-day 7-day baseline median (`PERCENTILE_CONT`, as_of-safe). Signals: session drop rate,
  HO/RRC setup success, cell availability, high-PRB (`info` only), sleeping-cell volume ratio, UL
  noise rise, transport loss (absolute `DEGRADED_LOSS_FLOOR_PCT`), queue drops/CRC errors (baseline-
  relative, `info` only — see note below), link-down (critical, absolute), plus two **generic**
  signals (not tied to one incident's exact symptom, so they catch a whole failure-mode family):
  `thp_degradation_pct` (site-wide `dl_user_thp_mbps` drop ≥ `THP_DROP_RATIO` vs. baseline, *at
  comparable-or-lower PRB load* — guards against a drop fully explained by more users sharing the
  same capacity) and `traffic_drop_with_alarm` (cell volume drop ≥ `VOLUME_DROP_RATIO` vs. baseline,
  co-occurring with an active physical equipment/environment alarm — VSWR, HVAC, temperature — on the
  same site).
- **Key finding:** `out_queue_drops`/`in_crc_errors` are never exactly zero in normal operation and
  legitimately spike 3-20× baseline under heavy event load with **no** underlying fault (confirmed
  against the 17-Oct "expected event load" scenario) — reported at `severity="info"`, never alone
  sufficient to raise an incident, same rule as `high_prb`.
- **as_of rule:** `cell_pm_filter`/`transport_pm_filter`, identical to every M3-A tool.

### `group_incidents(anomalies, as_of, backend=None) -> (list[CandidateIncident], list[dict])`
- **Purpose:** clusters anomalies by ring (resolving cell/site→ring via `dim_cell`/`dim_site`) into
  candidate incidents; a ring whose anomalies are *all* `severity="info"` is reported as
  `informational`, not an incident — "high PRB/queue-drops alone" must never look like a fault. If
  real anomalies span `MARKET_WIDE_RING_THRESHOLD`+ distinct rings at the same `as_of` snapshot, every
  ring-scoped incident is merged into one `scope="market"` candidate incident instead — a core-domain
  fault (e.g. an AMF pool overload) shows up as the *same* KPI symptom spread across most of the
  network, not a ring-local one — with any active CORE alarm (`alarms.get_core_alarms`) attached as
  `core_evidence`.
- **Sample (real data):** primary scenario 19:15 → 1 critical incident, ring `R3`, sites `MKC021/022/027/028`,
  top symptoms `loss_pct`/`sess_drop_rate_pct`; 17-Oct 21:00 → R3/R4 correctly `informational`
  ("high PRB/queue-drops alone, no real-fault signal"); 9-Oct 09:00 → sleeping cell `MKC038-CL`
  (ring `R4`, site `MKC038`); 6-Oct 11:00 → critical, ring `R5`, sites `MKC048/049/050`; 13-Oct
  08:00 → warning, ring `R1`, sites `MKC001`-`005`, symptom `ho_sr_pct`; 4-Oct 17:00 → critical, site
  `MKC006`; 19-Oct 08:45 → `scope="market"`, `rings=["R1","R2","R3","R4","R5"]`, `core_evidence`
  citing the `AMF-POOL1-02` "Processing overload" alarm.

`tests/eval/detection_report.py` (the only file allowed to read `qih_telecom_synthetic_v1/eval/`)
scores this pair against all 15 ground-truth incidents (13/13 real-fault incidents detected, 2
negative controls correctly produce no incident) — run via `just detection-report`.

## knowledge.py — Knowledge vault RAG (M4)

Unlike every tool above, there is no `DataBackend` here: the index is a local parquet file
(`data/kb/kb_chunks.parquet`, built by `scripts/build_kb_index.py` / `just build-kb`) loaded via
`nih.rag.index.get_knowledge_index()`, mirroring `nih.data.factory.get_backend()`'s cached-singleton
pattern; both tools take an `index: KnowledgeIndex | None = None` instead of `backend`.

### `search_knowledge(query, as_of, k=5, doc_types=None, index=None) -> ToolResult`
- **Purpose:** hybrid (BM25 + embedding, RRF-fused) search over release notes, upgrade/rollback
  procedures, runbooks, and post-incident reports — `nih.rag.retriever.retrieve`. Returns one
  `Evidence` whose rows are the ranked hits (`doc_id`, `title`, `doc_type`, `owner`, `doc_date`,
  `section_path`, `snippet`, `score`).
- **as_of rule:** `nih.tools.asof.kb_doc_visible(doc_date, as_of)` — date-granularity (`doc_date`
  carries no time-of-day): a document is visible iff `doc_date <= as_of.date()`.
- **Sample (real data, primary scenario `as_of` = 2026-10-30 19:15):** `"packet loss and queue drops under heavy
  load after router upgrade to 7.5.0"` → rank 2 `KV-001 :: 5. Known issues > KI-7712`, rank 3 `KV-004
  :: Root cause`; the same query at `as_of = 2026-10-18` returns no `KV-001` chunk at all (published
  19 Oct). Labelled set (`backend/tests/data/kb_queries.yaml`): hit@1 = 5/6, hit@3 = 6/6, hit@5 = 6/6.

### `get_document(doc_id, as_of, index=None) -> ToolResult`
- **Purpose:** every visible chunk of one document by id (e.g. `"KV-001"`) — the full
  procedure/report, once `search_knowledge` has pointed at it.
- **as_of rule:** same `kb_doc_visible` check as `search_knowledge`, applied to the whole document;
  an unknown `doc_id` or one not yet visible returns an empty result with a warning (distinct
  messages for each case).

## registry.py

`list_tools()`/`get_tool(name)` expose every function above as a `ToolSpec(name, description,
args_model, handler)` for M5's LangGraph/LangChain tool-calling — nothing here changes tool
behaviour, it only describes what already exists. `ToolSpec.handler` is typed `Callable[..., Any]`
(not `Callable[..., ToolResult]`) so `detect_anomalies`/`group_incidents`' typed-list returns don't
need an artificial wrapper; every other tool, including the 20 query templates, still returns
`ToolResult`.
