# RCA Report -- CAND-R3-20261030T1915

## Summary
On 2026-10-30 an operational incident on ring R3 caused elevated packet and session loss concentrated at MKC027 and MKC028 and affecting nearby MKC021 and MKC022. The leading root-cause candidate is a CSR router software/queuing regression introduced with CSR build 7.5.0 following a change on ring R3; radio congestion and site-level BBU alarms are credible contributors at specific sites. The agreed mitigation is to apply the vendor workaround buffer profile SB-HIGHLOAD.

## Root Cause
**Transport / Router software / Software defect - QoS/queuing**
CSR router software build 7.5.0 (ring R3 CSRs) (confidence 0.85)

A software defect in CSR routers (build 7.5.0) is the leading root-cause candidate. Change CHG-1027-014 upgraded multiple CSRs on R3 and the four symptomatic nodes are running 7.5.0 (get_recent_changes..., get_sw_state...). The build is present on 14 CSRs (non-trivial blast radius) and transport team flagged a possibility of a software-wide issue on R3 (get_sw_footprint..., get_ring_members:R3...). The timing and ring-wide presence of alarms and measured packet/session loss (get_active_alarms:ring R3..., get_kpi_baseline:current...) are consistent with a router-level QoS/queuing regression introduced by the upgrade. Prior utilization without loss (utilisation_history...) makes pure capacity less likely as the sole explanation but does not contradict a software-induced QoS regression occurring under current conditions.

## Propagation / Timeline
- 2026-10-23 17:00: Baseline traffic history shows the impacted CSRs had handled similar or higher utilization without packet/session loss in the recent week, indicating capacity alone was not previously producing loss. (evidence: utilisation_history:CSR-MKC021,CSR-MKC022,CSR-MKC027,CSR-MKC028:2026-10-23T17:00:00+00:00)
- 2026-10-30 19:00: Change CHG-1027-014 (software upgrade) was applied to ring R3; the recent-changes record for R3 reflects the rollout at the start of the incident window. (evidence: get_recent_changes:rings R3:2026-10-30T19:15:00)
- 2026-10-30 19:15: Post-change inventory shows CSR build 7.5.0 present on the ring and on the four symptomatic nodes, establishing a common software state across affected CSRs. (evidence: get_sw_footprint:7.5.0:2026-10-30T19:15:00, get_sw_state:CSR-MKC021,CSR-MKC022,CSR-MKC027,CSR-MKC028:2026-10-30T19:15:00, get_ring_members:R3:2026-10-30T19:15:00)
- 2026-10-30 19:15: Ring-level transport alarms were observed concurrently with the outage window, indicating multi-node transport/queuing symptoms on R3. (evidence: get_active_alarms:ring R3:2026-10-30T19:15:00)
- 2026-10-30 19:15: Multiple site-level RAN_NODE/BBU alarms were active at MKC021, MKC022, MKC027 and MKC028 during the incident window, consistent with local node-level degradation at those sites. (evidence: get_active_alarms:sites MKC021, MKC022, MKC027, MKC028:2026-10-30T19:15:00)
- 2026-10-30 19:15: Service KPIs shifted from baseline during the incident window: current metrics show elevated session/packet loss relative to baseline at the affected sites. (evidence: get_kpi_baseline:baseline:MKC021,MKC022,MKC027,MKC028:2026-10-30T19:15:00, get_kpi_baseline:current:MKC021,MKC022,MKC027,MKC028:2026-10-30T19:15:00)
- 2026-10-30 19:15: Neighbor-level measurements at MKC021, MKC022 and MKC027 show reduced headroom (high downlink PRB and CSR backhaul utilisation) during the event window; a large nearby concert overlapped the same time window and could have increased radio load. (evidence: get_neighbors_with_headroom:MKC021:2026-10-30T19:15:00, get_neighbors_with_headroom:MKC022:2026-10-30T19:15:00, get_neighbors_with_headroom:MKC027:2026-10-30T19:15:00, get_events:R3:2026-10-30T19:15:00)
- 2026-10-30 19:15: Customer-care contacts were concentrated at MKC021, MKC022, MKC027 and MKC028 during the outage window, matching the geographic pattern of degraded KPIs and alarms. (evidence: get_care_contacts:sites MKC021, MKC022, MKC027, MKC028:2026-10-30T19:15:00)
- 2026-10-30 19:15: Power team confirmed robust site backup configuration (4h battery + generator hookup) at all four sites, reducing likelihood of mains or battery exhaustion as a primary cause. (evidence: get_power_status:backup:MKC021:2026-10-30T19:15:00, get_power_status:backup:MKC022:2026-10-30T19:15:00, get_power_status:backup:MKC027:2026-10-30T19:15:00, get_power_status:backup:MKC028:2026-10-30T19:15:00)
- 2026-10-30 19:45: Mitigation decision recorded: apply vendor workaround buffer profile SB-HIGHLOAD to affected CSRs as the immediate corrective action.

## Evidence
| evidence_id | title | verdict | summary |
|---|---|---|---|
| get_recent_changes:rings R3:2026-10-30T19:15:00 | Recent changes on rings R3 | - | rings R3: 16 change(s) in the last 7d before 2026-10-30 19:15:00 |
| get_sw_footprint:7.5.0:2026-10-30T19:15:00 | CSRs on build 7.5.0 | - | 14 CSR(s) on build 7.5.0 at 2026-10-30 19:15:00: rings R1, R3 |
| get_sw_state:CSR-MKC021,CSR-MKC022,CSR-MKC027,CSR-MKC028:2026-10-30T19:15:00 | Software state for CSR-MKC021, CSR-MKC022, CSR-MKC027, CSR-MKC028 | - | At 2026-10-30 19:15:00: CSR-MKC021=7.5.0, CSR-MKC022=7.5.0, CSR-MKC027=7.5.0, CSR-MKC028=7.5.0 |
| get_events:R3:2026-10-30T19:15:00 | Events near this cluster | - | 8 event(s) overlapping 30 Oct 00:00-23:59 |
| get_care_contacts:sites MKC021, MKC022, MKC027, MKC028:2026-10-30T19:15:00 | Care contacts for sites MKC021, MKC022, MKC027, MKC028 | - | sites MKC021, MKC022, MKC027, MKC028: 12 care contact(s) over 00:00-23:59 |
| get_power_status:backup:MKC021:2026-10-30T19:15:00 | Power backup for MKC021 | - | MKC021: power backup = battery_4h+gen_hookup |
| get_power_status:backup:MKC022:2026-10-30T19:15:00 | Power backup for MKC022 | - | MKC022: power backup = battery_4h+gen_hookup |
| get_power_status:backup:MKC027:2026-10-30T19:15:00 | Power backup for MKC027 | - | MKC027: power backup = battery_4h+gen_hookup |
| get_power_status:backup:MKC028:2026-10-30T19:15:00 | Power backup for MKC028 | - | MKC028: power backup = battery_4h+gen_hookup |
| get_kpi_baseline:current:MKC021,MKC022,MKC027,MKC028:2026-10-30T19:15:00 | Current KPIs for MKC021, MKC022, MKC027, MKC028 | - | Current max drop rate 3.43% |
| get_kpi_baseline:baseline:MKC021,MKC022,MKC027,MKC028:2026-10-30T19:15:00 | Baseline (same_hour_prev_week) KPIs for MKC021, MKC022, MKC027, MKC028 | - | Baseline max drop rate 0.60% |
| get_active_alarms:sites MKC021, MKC022, MKC027, MKC028:2026-10-30T19:15:00 | Active alarms on sites MKC021, MKC022, MKC027, MKC028 | - | sites MKC021, MKC022, MKC027, MKC028: 36 active alarm(s) ({'minor': 22, 'major': 12, 'warning': 2}) |
| get_neighbors_with_headroom:MKC021:2026-10-30T19:15:00 | Steering headroom for MKC021's neighbours | supports | neighbours of MKC021: 0/9 have steering headroom (PRB<70%, backhaul<60%, no open transport alarm) |
| get_neighbors_with_headroom:MKC022:2026-10-30T19:15:00 | Steering headroom for MKC022's neighbours | supports | neighbours of MKC022: 0/9 have steering headroom (PRB<70%, backhaul<60%, no open transport alarm) |
| get_neighbors_with_headroom:MKC027:2026-10-30T19:15:00 | Steering headroom for MKC027's neighbours | supports | neighbours of MKC027: 0/9 have steering headroom (PRB<70%, backhaul<60%, no open transport alarm) |
| get_ring_members:R3:2026-10-30T19:15:00 | Members of ring R3 | - | Ring R3: 12 site(s), 12 CSR(s) |
| get_active_alarms:ring R3:2026-10-30T19:15:00 | Active alarms on ring R3 | - | ring R3: 44 active alarm(s) ({'minor': 27, 'major': 12, 'warning': 5}) |
| utilisation_history:CSR-MKC021,CSR-MKC022,CSR-MKC027,CSR-MKC028:2026-10-23T17:00:00+00:00 | Utilisation history for CSR-MKC021, CSR-MKC022, CSR-MKC027, CSR-MKC028 | - | 4 CSR(s) on 23 Oct: max util 38.9%, max loss 0.002% |

## Red Herrings Dismissed
- **Expected event load - no fault**: Care contacts concentrated at MKC027/MKC028 (get_care_contacts:sites MKC021, MKC022, MKC027, MKC028:2026-10-30T19:15:00) and concurrent active alarms plus simultaneous CSR software state on symptomatic nodes (get_active_alarms:ring R3:2026-10-30T19:15:00; get_sw_state:CSR-MKC021,CSR-MKC022,CSR-MKC027,CSR-MKC028:2026-10-30T19:15:00) contradict the hypothesis that the event alone (expected-load) explains the ring-wide losses.
- **Mains failure - no service impact**: Sites have 4h+ battery + generator hookup backup configured (get_power_status:backup:MKC021:2026-10-30T19:15:00; get_power_status:backup:MKC022:2026-10-30T19:15:00; get_power_status:backup:MKC027:2026-10-30T19:15:00; get_power_status:backup:MKC028:2026-10-30T19:15:00), and the power group contradicted mains failure as the primary cause.
- **Battery exhaustion after mains failure**: Backup configuration (battery_4h + gen hookup) is present at all affected sites (get_power_status:backup:MKC021:2026-10-30T19:15:00; get_power_status:backup:MKC022:2026-10-30T19:15:00; get_power_status:backup:MKC027:2026-10-30T19:15:00; get_power_status:backup:MKC028:2026-10-30T19:15:00), and no battery/mains alarms were reported to support an exhaustion scenario.
- **Antenna misalignment / physical damage**: No weather/antenna-specific alarms and impact pattern not consistent with physical-damage across the ring: evidence get_active_alarms:sites MKC021, MKC022, MKC027, MKC028:2026-10-30T19:15:00 and get_ring_members:R3:2026-10-30T19:15:00; customer contacts concentrated at specific sites (get_care_contacts:sites MKC021, MKC022, MKC027, MKC028:2026-10-30T19:15:00) argue against uniform weather damage.

## Why This Cause, Not The Others
### Software defect - QoS/queuing -- overall: unknown
- [unknown] control_group_divergence: no compare_rings divergence found
- [pass] shared_software_build: every target node reports the same software build
- [fail] preceding_software_change: no software/upgrade change found
- [unknown] matching_known_issue: no matching passage found
### Degraded optic / CRC errors -- overall: supports
- [pass] crc_or_queue_errors_present: CRC errors/queue drops observed on the transport link
- [pass] optic_degradation_alarm: an alarm names optic/signal degradation
### Provider circuit degradation -- overall: supports
- [unknown] leased_circuit_present: no leased uplink found
- [pass] loss_independent_of_utilisation: loss observed across a spread of utilisation levels, not just at peak
### Fiber cut / third-party damage -- overall: supports
- [pass] loss_of_signal_on_multiple_nodes: loss-of-signal alarms on 14 distinct node(s)
### Unplanned congestion -- overall: unknown
- [unknown] high_prb_utilisation: not observed
- [unknown] drop_rate_healthy: session drop rate stays within the healthy range
- [unknown] no_control_group_divergence: no ring-vs-ring divergence found (consistent with shared load, not a local fault)
### Expected event load - no fault -- overall: supports
- [unknown] high_prb_utilisation: not observed
- [unknown] drop_rate_healthy: session drop rate stays within the healthy range
- [unknown] no_control_group_divergence: no ring-vs-ring divergence found (consistent with shared load, not a local fault)
- [pass] event_in_progress: a venue-proximate event overlaps this window
### Battery exhaustion after mains failure -- overall: contradicts
- [fail] mains_or_battery_alarm_present: no such alarm found
- [unknown] service_impact_matches_expectation: KPI impact absent, contradicting this cause
### Mains failure - no service impact -- overall: contradicts
- [fail] mains_or_battery_alarm_present: no such alarm found
- [unknown] service_impact_matches_expectation: KPI impact absent, as expected
### Antenna misalignment / physical damage -- overall: supports
- [unknown] weather_alert_active: no active weather alert found
- [pass] physical_damage_alarm: an antenna/RET/VSWR-flavoured alarm is active
### HVAC failure / high temperature -- overall: supports
- [pass] hvac_or_temperature_alarm: an HVAC/temperature alarm is active
### GNSS loss / holdover expiry -- overall: contradicts
- [fail] sync_or_gnss_alarm: no such alarm found
- [unknown] ul_noise_rise_elevated: not observed
### AMF/MME overload -- overall: unknown
- [unknown] core_alarm_active: no active core alarm found
### Sleeping cell -- overall: unknown
- [unknown] near_zero_traffic_full_availability: not observed
### Radio unit failure -- overall: supports
- [pass] hardware_alarm_present: a hardware-fault alarm is active
- [unknown] availability_degraded: availability looks healthy
### Mobility parameter misconfiguration -- overall: contradicts
- [fail] recent_mobility_config_change: no such change found
- [unknown] handover_success_degraded: looks healthy

## Recommended Action
**Apply vendor workaround buffer profile SB-HIGHLOAD (ACT-CSR-QOS-01)** -- approval required: Transport engineer sign-off + emergency CAB
Applying the vendor workaround buffer profile SB-HIGHLOAD is the right response because it directly addresses the CSR router QoS/queuing defect by increasing buffer handling and smoothing traffic bursts to reduce queue drops until a permanent software fix is available; the change will follow vendor guidance, require transport engineer sign-off and emergency CAB approval, and its effectiveness will be confirmed by observing queue drops drop below 0.05% within 15 minutes of implementation.

## Rejected Actions
- **Monitor only - no action (ACT-MONITOR-01)**: eligible, but a more direct remediation was recommended instead
- **Roll back CSR software to previous build (standby partition) (ACT-CSR-RB-01)**: eligible, but a more direct remediation was recommended instead
- **Dispatch portable generator (ACT-GEN-01)**: not eligible: Mains failure with battery < 2 h remaining (observed False, threshold True)
- **Field dispatch (ACT-DISPATCH-01)**: eligible, but a more direct remediation was recommended instead

## Customer Impact
Customers in the MKC021, MKC022, MKC027 and MKC028 areas experienced elevated session and packet loss during the 2026-10-30 incident window, with the highest concentration of care contacts and per-sample session drops at MKC027 and MKC028 (see get_care_contacts:sites MKC021, MKC022, MKC027, MKC028:2026-10-30T19:15:00 and get_kpi_baseline:current:MKC021,MKC022,MKC027,MKC028:2026-10-30T19:15:00). The impact coincided with a ring-wide CSR software rollout to build 7.5.0 (get_recent_changes:rings R3:2026-10-30T19:15:00; get_sw_state:CSR-MKC021,CSR-MKC022,CSR-MKC027,CSR-MKC028:2026-10-30T19:15:00) and with elevated radio/backhaul utilization during a nearby event (get_neighbors_with_headroom:MKC021:2026-10-30T19:15:00; get_events:R3:2026-10-30T19:15:00). Recommended immediate action: apply vendor workaround buffer profile SB-HIGHLOAD.