# 01 · Plan – Network Intelligence Hub (Verizon RCA demo)

PACE stage: **Plan – approved**. Owner: Bharath (LatentView). Demo audience: Verizon, mixed technical and business.

## Problem
When a network outage or degradation happens, NOC engineers sift through thousands of alarms, KPI
drops, config changes and tickets across tools to work out what broke, why, and who is impacted. That
takes hours (high MTTR). Look-alike symptoms (e.g. "it looks like capacity") lead to wrong actions.

## Solution
A **Network Intelligence Hub** portal:
1. **Root Cause AI** – a LangGraph multi-agent system that, given an incident or a question and a
   replay time (`as_of`), gathers evidence across RAN KPIs, transport KPIs, alarms, changes,
   software history, topology, events, weather, tickets and knowledge documents. It ranks root causes
   with confidence, explains how the fault spread, and recommends a catalogued action for human approval.
2. **BI Dashboards** – embedded Power BI (PPU, user-owns-data) on Databricks for live monitoring.
3. **Network Overview, Ask the Network (text-to-SQL), Knowledge Base, Replay/Settings.**

## Users and success metrics
- Users: NOC engineers, network ops managers.
- Correct root cause ranked #1 and correct action on replay scenarios RS-01..RS-07 (eval harness).
- Unsafe action avoided (e.g. reject traffic steering in RS-02).
- Time to diagnosis: minutes (agent run < ~90 s) vs hours in the as-is process. Primary scenario case: answer at
  30 Oct 19:15, about 6 h before the vendor did.
- Alarm noise reduction: many alarms → 1 root cause plus its symptoms.
- Positioning: TM Forum autonomous networks, moving fault management from L2/L3 toward L4 with a human in the loop.

## Scope
**Main demo:** primary scenario incident **INC-1016** (CSR-OS 7.5.0 buffer defect under concert load; looks like
capacity; steering makes it worse).
**Extra replays:** INC-1002 fiber cut (A), INC-1006 config-change HO failures (B), INC-1001 battery
exhaustion after mains failure (C), precursor INC-1015 (catch it early).
**Look-alikes ("doesn't over-react"):** INC-1007 provider circuit, INC-1009 expected event load.
**Out of scope:** real Verizon data, autonomous execution of actions, external user login.

## Constraints
Demo next week. Presented by LatentView on its own machine. Synthetic data only. Offline fallback required.
