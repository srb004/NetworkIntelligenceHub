---
name: telecom-network-analytics
description: Telecom and network-data domain expert (5G/LTE RAN, core, OSS/BSS, KPIs, CDRs, AI use cases, Verizon context). Use for any telecom, network data, KPI, or Verizon demo work.
---

# Telecom & Network Analytics Domain Skill

Use this as the domain grounding whenever work touches telecom networks, network data, KPIs, or the Verizon demo. Always state assumptions about which network generation (4G LTE / 5G NSA / 5G SA) and which data domain a question refers to.

## 1. Network architecture (mental model)

| Layer | 4G LTE | 5G | What data it produces |
|---|---|---|---|
| Device (UE) | UE | UE | RSRP, RSRQ, SINR, CQI, app QoE, drive-test / crowdsourced (MDT) |
| RAN | eNodeB (eNB) | gNodeB (gNB), split into CU / DU / RU (O-RAN) | PM counters (15-min ROPs), alarms, config (CM), traces |
| Transport | Backhaul/fronthaul (fiber, microwave) | Same + midhaul | Link utilization, latency, jitter, packet loss |
| Core | EPC: MME, SGW, PGW, HSS, PCRF | 5GC (service-based): AMF, SMF, UPF, AUSF, UDM, PCF, NRF, NSSF, NWDAF | Session/attach logs, signaling (NAS/S1AP/NGAP), xDRs |
| OSS | Fault (FM), Performance (PM), Configuration (CM), Inventory | + orchestration, intent, SMO/RIC | Alarms, tickets, topology, change logs |
| BSS | Billing, CRM, charging (OCS/CHF), product catalog | + slice/service billing | CDRs, usage, plans, care interactions, churn |

Key 5G concepts: **5G NSA** (5G radio anchored on LTE core) vs **5G SA** (native 5GC). **Network slicing** (S-NSSAI = SST + SD; eMBB / URLLC / mMTC). **NWDAF** = 3GPP's analytics function in the 5G core. **MEC** = edge compute. **FWA** = fixed wireless access (major Verizon growth line). Spectrum bands: low-band, mid-band / C-band (Verizon's key 5G Ultra Wideband layer), mmWave.

**O-RAN**: SMO (Service Management & Orchestration) hosts the **Non-RT RIC** running **rApps** (>1s loops: energy saving, planning, optimization). **Near-RT RIC** runs **xApps** (10ms–1s loops: traffic steering, interference, QoS). Interfaces: A1 (policy), E2 (near-RT control), O1 (FCAPS mgmt), O2 (cloud infra).

## 2. Core KPIs (3GPP TS 32.450/32.451 family, TS 28.554 for 5G)

Group KPIs into the classic five families. Always compute from counters (numerator/denominator), never average percentages across cells — aggregate counters first, then divide.

| Family | KPI | Typical formula (simplified) | Healthy rule-of-thumb |
|---|---|---|---|
| Accessibility | RRC setup success rate | RRC success / RRC attempts | > 99% |
|  | E-RAB / QoS-flow setup success | ERAB(QF) success / attempts | > 99% |
|  | Call Setup Success Rate (CSSR) | RRC SR × ERAB SR | > 98.5% |
| Retainability | Drop call rate (E-RAB / PDU session drop) | abnormal releases / total releases | < 1% |
| Integrity | DL / UL user throughput | volume / active transfer time (exclude last TTI) | context-dependent |
|  | Latency, packet loss, BLER | — | BLER ~10% target |
| Mobility | Handover success rate (intra/inter-freq, inter-RAT, 5G↔LTE) | HO success / HO attempts | > 98% |
| Availability | Cell availability | (period − outage time) / period | > 99.9% |
| Utilization / capacity | PRB utilization DL/UL | used PRBs / available PRBs | > 70–80% busy hour = congestion risk |
|  | Active / connected users, traffic volume | — | trend for capacity planning |
| Radio quality | RSRP, RSRQ, SINR, CQI distributions | — | RSRP > −100 dBm good; SINR > 13 dB good |
| Energy | Energy per GB, sleep-mode hours | kWh / GB | sustainability KPIs |

Business/BSS KPIs: ARPU, churn rate, NPS, care contacts per 1k subs, first-call resolution, FWA adds, postpaid phone net adds, MTTR, MTTD, ticket backlog.

Time conventions: PM data in 15-min (sometimes 5/60-min) ROP granularity; **busy hour** = hour with max traffic per cell/day; report at cell → sector → site → cluster/market → region hierarchy.

## 3. Common data entities & schemas

- **Cell / site inventory**: site_id, cell_id (ECGI/NCGI), eNB/gNB id, lat/lon, azimuth, band, technology, vendor (Ericsson, Samsung, Nokia), market, cluster.
- **PM counters**: timestamp, cell_id, counter_name, value (wide or long format; vendor-specific counter names — keep a mapping table).
- **Alarms (FM)**: alarm_id, ne_id, severity (critical/major/minor/warning), probable_cause, raised_ts, cleared_ts. Expect alarm storms; dedupe and correlate (root vs symptom).
- **CM / change log**: parameter, old/new value, change_ts, change ticket — essential for “what changed before the KPI dropped?”.
- **CDR / xDR / IPDR**: subscriber (hashed IMSI/MSISDN), start_ts, duration, bytes up/down, cell_id, service type, termination cause.
- **Tickets / trouble reports**: customer & network tickets, free text (great for LLM summarization/classification).
- **Customer**: plan, tenure, device, ARPU, care interactions, churn flag.

PII rule: IMSI, IMEI, MSISDN, names, precise location trails are PII/CPNI (US FCC CPNI rules). Always hash/tokenize, aggregate, or synthesize. **For demos, use synthetic data only.**

## 4. AI / ML use-case catalog (pick for demos)

| Use case | Data | Technique | Value story |
|---|---|---|---|
| KPI anomaly detection | PM counters | Seasonal baselines, STL, Isolation Forest, Prophet, LSTM/AE | Catch degradations before customers do (lower MTTD) |
| Root-cause analysis | Alarms + CM + PM + topology | Correlation, graph analytics, causal ranking, LLM reasoning | Lower MTTR; “what changed?” |
| Alarm correlation / noise reduction | FM | Clustering, temporal-topological grouping | Fewer tickets, focus on root alarms |
| Capacity forecasting | PRB, traffic, users | Time-series forecasting (hierarchical) | Targeted capex, C-band/FWA planning |
| Energy saving | Traffic + config | Forecast + policy (cell sleep) — rApp-style | Opex & sustainability |
| Customer churn / experience | CDR, care, network QoE per subscriber | GBM, survival models, SHAP | Link network experience → revenue |
| Ticket triage / NOC copilot | Tickets, runbooks, KPIs | LLM + RAG + tool calling (text-to-SQL) | Faster triage, natural-language network Q&A |
| Slice SLA assurance | Slice KPIs, orchestration | Forecast + closed loop | Monetize slicing (e.g., time-bound slices) |
| Fraud (SIM-box, IRSF) | CDRs | Rules + anomaly models | Revenue protection |

Agentic/GenAI pattern (very current): **NOC/network copilot** — LLM agent with tools (KPI query, alarm lookup, change-log lookup, topology), producing an evidence-backed RCA narrative and recommended action with a human approval step (TM Forum L3→L4 autonomy).

## 5. Industry & Verizon context (as of Nov 2026 — re-verify before quoting)

- Verizon reported **70M+ autonomous network actions in 2025**; AI assistants (incl. Anthropic Claude models) used by engineers for config scripts, radio parameter optimization, troubleshooting, ops data analysis. (TelecomLead, Jun 2026)
- Verizon Business + **Amdocs**: AI in OSS/BSS, AI ops in managed network services, service orchestration for **network slicing** with flexible commercial constructs (e.g., a slice used for 4 hours, billed accordingly). (MWC 2026)
- Verizon frames AI in three lenses: applied AI for employee/customer experience & efficiency; AI embedded in products; enabling the customer AI ecosystem (robotics, drones → uplink & slicing demand).
- **TM Forum Autonomous Networks** levels L0–L5; dimensions scored: awareness, analysis, decision, execution, intent. L4 = system handles all but intent in select scenarios; L5 = all scenarios, system sets intent. 81% of operators target L4+ by 2030; ~21% at L3+.
- Industry: ~3.1B global 5G subs (Q1 2026), mobile data traffic +22% YoY (Ericsson).

Demo framing tip: position the tool as moving a scenario (e.g., RAN fault management) up the autonomy ladder — observe → explain → recommend → (approved) act.

## 6. Glossary quick reference

ROP (result output period), PM/FM/CM, NE (network element), ECGI/NCGI (cell global IDs), PCI (physical cell id), EARFCN/NR-ARFCN (channel), TTI, PRB, QCI/5QI, CQI, MIMO/massive MIMO, beamforming, CA (carrier aggregation), ENDC (LTE+NR dual connectivity), VoLTE/VoNR, IMS, SON (self-organizing network), MDT, NOC, MTTR/MTTD, SLA, CPNI.

## 7. How to answer telecom questions

1. Identify domain (RAN / transport / core / OSS / BSS / customer) and technology.
2. Name the exact KPIs with numerator/denominator and granularity.
3. Flag data quality traps: counter resets, missing ROPs, vendor counter differences, cell renames/re-homes, DST/timezone, alarm storms.
4. Recommend analysis + business value (MTTR, opex, churn, capex).
5. Cite sources for any market/company facts and re-verify with web search if older than ~3 months.
