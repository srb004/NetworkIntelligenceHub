# RCA Report -- CAND-R3-20261030T1915

## Most Likely Root Cause
Transport-router software defect in CSR OS 7.5.0 caused QoS/queuing degradation on ring R3. (confidence 0.87)
- CSR build 7.5.0 is present on 12 CSRs, indicating a wide footprint of the build ('[8]').
- Ring R3 showed 44 active, uncleared alarms referencing MKC02x-BBU entries at incident time ('[3]').
- Four Riverside sites exhibited elevated session-drop and packet-loss KPIs and increased customer-care contacts ('[4]', '[6]').

## How To Resolve It Now
**Apply vendor workaround buffer profile SB-HIGHLOAD (ACT-CSR-QOS-01)** -- approval: Transport engineer sign-off + emergency CAB
Applying the SB-HIGHLOAD buffer profile should reduce queue drops to below 0.05% within 15 minutes.
Verification: Queue drops < 0.05% within 15 min
Alternative: Revert to SB-DEFAULT

## How To Handle It In The Future
- Validate vendor-known software defects and recommended workarounds before wide rollouts.
- Pilot OS changes under representative peak load and measure queuing/QoS metrics before mass deployment.
- Add staged deployment gates and automated rollback triggers when ring-scoped alarms or queue metrics spike.
- Alert on early QoS/queue precursor signals so mitigations (buffer profiles or rollbacks) can be applied before customer impact.

## Evidence
| # | title | verdict | summary |
|---|---|---|---|
| 1 | Recent changes on rings R3 | - | rings R3: 16 change(s) in the last 7d before 2026-10-30 19:15:00 |
| 2 | CSRs on build 7.5.0 | - | 14 CSR(s) on build 7.5.0 at 2026-10-30 19:15:00: rings R1, R3 |
| 3 | Active alarms on ring R3 | - | ring R3: 44 active alarm(s) ({'minor': 27, 'major': 12, 'warning': 5}) |
| 4 | Site KPIs for MKC021, MKC022, MKC027, MKC028 | - | 4 site(s): max drop rate 3.43% at max PRB util 88.4% over 18:15-19:15 |
| 5 | Cell KPIs for sites MKC021, MKC022, MKC027, MKC028 | - | sites MKC021, MKC022, MKC027, MKC028: max drop rate 3.60%, max PRB util 90.2% over 18:15-19:15 |
| 6 | Care contacts for sites MKC021, MKC022, MKC027, MKC028 | - | sites MKC021, MKC022, MKC027, MKC028: 10 care contact(s) over 15:00-19:15 |
| 7 | Ring R3 loss at comparable utilisation | supports | R3: mean loss 2.928% at util >= 91.2% (peak 99.7%) |
| 8 | Software state for CSR-MKC021, CSR-MKC022, CSR-MKC023, CSR-MKC024, CSR-MKC025, CSR-MKC026, CSR-MKC027, CSR-MKC028, CSR-MKC029, CSR-MKC030, CSR-MKC031, CSR-MKC032 | - | At 2026-10-30 19:15:00: CSR-MKC021=7.5.0, CSR-MKC022=7.5.0, CSR-MKC023=7.5.0, CSR-MKC024=7.5.0, CSR-MKC025=7.5.0, CSR-MKC026=7.5.0, CSR-MKC027=7.5.0, CSR-MKC028=7.5.0, CSR-MKC029=7.5.0, CSR-MKC030=7.5.0, CSR-MKC031=7.5.0, CSR-MKC032=7.5.0 |
| 9 | Knowledge vault search: 'packet loss, session drop rate under heavy load after a router software upgrade to build 7.5.0' | - | Top match: KV-001 - 6. Upgrade notes (score 0.031) |

## Recommended Action
**Apply vendor workaround buffer profile SB-HIGHLOAD (ACT-CSR-QOS-01)** -- approval required: Transport engineer sign-off + emergency CAB
Applying the vendor-recommended SB-HIGHLOAD buffer profile is the appropriate immediate response because it mitigates the CSR ring R3 QoS/queuing defect by increasing buffer headroom and smoothing burst handling, which should reduce packet drops while awaiting a software fix; this is a vendor-tested workaround for build 7.5.0. We will implement it only after transport engineer sign-off and emergency CAB approval, then monitor to confirm queue drops fall below 0.05% within 15 minutes to validate the mitigation.

## Rejected Actions
- **Monitor only - no action (ACT-MONITOR-01)**: eligible, but a more direct remediation was recommended instead
- **Roll back CSR software to previous build (standby partition) (ACT-CSR-RB-01)**: eligible, but a more direct remediation was recommended instead
- **Traffic steering to neighbours (CIO / load balancing) (ACT-STEER-01)**: not eligible: Target neighbours PRB < 70% (observed 90.19, threshold 70.0); Target sites' backhaul utilisation < 60% (observed 99.73, threshold 60.0); No open transport alarms on target CSRs (observed 5, threshold 0); Blast radius <= 6 cells (observed 12, threshold 6)
- **Temporary capacity (cell-on-wheels / extra carrier) (ACT-CAP-TEMP-01)**: not eligible: Planned event (observed False, threshold True); Forecast PRB > 95% for > 1 h (observed 88.35666666666667, threshold 95.0)

## Customer Impact
Session drops and increased packet loss affected four Riverside sites, generating elevated customer-care contacts; the impact correlated with ring R3 alarms and the recent CSR 7.5.0 footprint.

## Timeline
- 2026-09-30 01:20: The 7.5.0 software build is present on 14 CSRs across rings R1 and R3 (i.e., the upgrade's footprint spans multiple rings). [2]
- 2026-10-27 01:08: A change record CHG-1027-014 documents a CSR-OS upgrade from 7.4.2 -> 7.5.0 targeting the Riverside East ring (12 CSRs). [1]
- 2026-10-27 01:16: At 2026-10-30 19:15:00: CSR-MKC021=7.5.0, CSR-MKC022=7.5.0, CSR-MKC023=7.5.0, CSR-MKC024=7.5.0, CSR-MKC025=7.5.0, CSR-MKC026=7.5.0, CSR-MKC027=7.5.0, CSR-MKC028=7.5.0, CSR-MKC029=7.5.0, CSR-MKC030=7.5.0, CSR-MKC031=7.5.0, CSR-MKC032=7.5.0 [8]
- 2026-10-30 15:15: R3: mean loss 2.928% at util >= 91.2% (peak 99.7%) [7]
- 2026-10-30 18:15: Riverside sites MKC021, MKC022, MKC027 and MKC028 show elevated session-drop rates during 18:15–19:15 (current max drop 3.43%) versus the same hour last week (baseline max 0.60%). [4]
- 2026-10-30 18:32: Ring R3 has 44 active alarms (27 minor, 12 major, 5 warning) at the observation time. [3]
- 2026-10-30 18:45: At cell granularity PRB DL utilisation is very high (up to 90.2%) and cell-level session-drop rates reach up to 3.6% over the same period. [5]

## Appendix

### Ruled-Out Alternatives
- **Unplanned congestion**: Although PRB utilisation is high ([5]) and customer impact is observed ([6]), the timing and ring-scoped nature of the problem (CSR OS 7.5.0 rollout: [1]; [2]) plus many active, uncleared R3 alarms ([3]) contradict a pure-capacity explanation.
- **Mains failure - no service impact**: Power backup configuration at MKC022/MKC027/MKC028 (battery_4h+gen_hookup) contradicts a mains-outage-only cause ([14]; [15]; [16]). Additionally, active unresolved R3 alarms and observed KPI degradation ([3]; [4]) contradict a mains-failure-without-impact scenario.
- **Expected event load - no fault**: No evidence of a planned event was found and elevated drops/customer contacts ([6]; [4]) coincide with a CSR OS rollout and R3 alarming ([1]; [2]), contradicting 'expected event - no fault'.

### Inconclusive Hypotheses
(none)

### Discriminator Scorecard
### Software defect - QoS/queuing -- overall: supports
- [pass] control_group_divergence: a compare_rings item shows the affected ring diverging from a peer control
- [pass] shared_software_build: every target node reports the same software build
- [pass] preceding_software_change: a recorded change's change_id matches the affected nodes' current software build
- [pass] matching_known_issue: a knowledge-vault passage scores above the relevance floor or was directly retrieved
### Degraded optic / CRC errors -- overall: supports
- [pass] crc_or_queue_errors_present: CRC errors/queue drops observed on the transport link
- [pass] optic_degradation_alarm: an alarm names optic/signal degradation
### Provider circuit degradation -- overall: supports
- [unknown] leased_circuit_present: no leased uplink found
- [pass] loss_independent_of_utilisation: loss observed across a spread of utilisation levels, not just at peak
### Fiber cut / third-party damage -- overall: contradicts
- [fail] loss_of_signal_on_multiple_nodes: loss-of-signal alarms on 1 distinct node(s)
### Unplanned congestion -- overall: contradicts
- [pass] high_prb_utilisation: PRB utilisation above the high-load informational threshold
- [fail] drop_rate_healthy: drop rate is elevated
- [fail] no_control_group_divergence: a control-group divergence was found -- contradicts a pure-capacity explanation
### Expected event load - no fault -- overall: contradicts
- [pass] high_prb_utilisation: PRB utilisation above the high-load informational threshold
- [fail] drop_rate_healthy: drop rate is elevated
- [fail] no_control_group_divergence: a control-group divergence was found -- contradicts a pure-capacity explanation
- [fail] event_in_progress: no event found
### Battery exhaustion after mains failure -- overall: unknown
- [fail] mains_or_battery_alarm_present: no such alarm found
- [pass] service_impact_matches_expectation: KPI impact present, as expected
### Mains failure - no service impact -- overall: contradicts
- [fail] mains_or_battery_alarm_present: no such alarm found
- [fail] service_impact_matches_expectation: KPI impact present, contradicting this cause
### Antenna misalignment / physical damage -- overall: supports
- [unknown] weather_alert_active: no active weather alert found
- [pass] physical_damage_alarm: an antenna/RET/VSWR-flavoured alarm is active
### HVAC failure / high temperature -- overall: supports
- [pass] hvac_or_temperature_alarm: an HVAC/temperature alarm is active
### GNSS loss / holdover expiry -- overall: contradicts
- [fail] sync_or_gnss_alarm: no such alarm found
- [fail] ul_noise_rise_elevated: not observed
### AMF/MME overload -- overall: unknown
- [unknown] core_alarm_active: no active core alarm found
### Sleeping cell -- overall: contradicts
- [fail] near_zero_traffic_full_availability: not observed
### Radio unit failure -- overall: unknown
- [pass] hardware_alarm_present: a hardware-fault alarm is active
- [fail] availability_degraded: availability looks healthy
### Mobility parameter misconfiguration -- overall: contradicts
- [fail] recent_mobility_config_change: no such change found
- [fail] handover_success_degraded: looks healthy

### Other Evidence
[10], [11], [12], [13], [14], [15], [16], [17], [18], [19], [20]

### Run Metadata
- as_of: 2026-10-30 19:15:00
- incident_id: CAND-R3-20261030T1915
- ranker_agreement_ratio: 1.0
- generated_at: 2026-11-10 17:56:29.238033

## Root Cause Detail
CSR ring R3 software build 7.5.0 (CHG-1027-014)

Most likely root cause is a transport-router software defect (QoS/queuing) associated with the CSR software upgrade CHG-1027-014 (7.4.2 -> 7.5.0) that had been rolled out onto ring R3 prior to the incident. The 7.5.0 build is present on multiple CSRs (blast radius beyond R3) so a build-related defect could affect multiple rings. Ring R3 shows many active, uncleared alarms (44 active alarms referencing MKC02x-BBU entries) at the incident time, and the service impact is distributed across the Riverside sites (elevated session-drop and packet-loss KPIs and customer care contacts). Together these facts are consistent with a router/software defect on R3 degrading QoS/queuing and causing the observed session drops across the affected sites.
