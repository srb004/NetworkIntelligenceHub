# PB-CORE-AMF-OVERLOAD - Core network (AMF/MME) overload playbook

Core network engineering | 5GC AMF / EPC MME signalling | Playbook CN-OPS-05 | Revision A

## 1. Recognising core-domain overload

- The signature is the SAME KPI anomaly (e.g. registration/attach success rate, RRC/E-RAB setup success) appearing simultaneously across many sites/rings at once, rather than concentrated on one ring or site.
- A single-ring or single-site pattern points to a RAN or transport cause instead, even if the KPI looks similar.

## 2. Triage

| Spread | Likely domain |
|---|---|
| 3+ rings/regions affected at the same time | Core (AMF/MME) |
| One ring or site only | RAN or transport |

1. Confirm the anomaly's geographic spread against the market topology.
2. Check active core-domain alarms (capacity, signalling-queue, or CPU-load) for the affected pool.
3. Check for a correlated event (market-wide software push, core maintenance window, or a genuine demand spike such as a mass-registration event).

## 3. Response

1. If a specific core function/pool is identified as the bottleneck, engage core network engineering to rebalance or scale it.
2. If overload traces to a recent core-side change, prefer rollback over a forward fix unless the change owner can confirm a safe parameter adjustment.
3. Communicate expected recovery time to NOC leadership given the market-wide impact.

## 4. Verification

Registration/attach and setup success rates return to the healthy range across every previously affected ring/region, sustained for 30 minutes.
