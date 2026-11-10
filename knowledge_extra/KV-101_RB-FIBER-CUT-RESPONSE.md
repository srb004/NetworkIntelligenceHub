# RB-FIBER-CUT-RESPONSE - Fiber cut response runbook

Transport operations | Outside plant / long-haul and metro fiber | Runbook FC-OPS-01 | Revision A

## 1. Detection

- Simultaneous loss-of-signal (LOS) alarms on multiple distinct nodes along one physical route is the strongest fiber-cut signal -- a single-node alarm is more often a card, optic, or power fault.
- Cross-check against the outside-plant route map: do the affected node pairs share a physical span?

## 2. Initial triage

| Signal | Likely cause | Action |
|---|---|---|
| LOS on 2+ distinct nodes on one span, no prior alarms | Fiber cut | Dispatch + carrier/right-of-way notification (below) |
| LOS on 1 node, optic/CRC alarms beforehand | Degraded optic | See PROC-OPTIC-CLEAN-CRC |
| Loss/drops rise gradually with utilisation, no LOS | Capacity, not a cut | Do not dispatch |

## 3. Response steps

1. Confirm ring/path protection has engaged -- traffic should reroute automatically on a protected ring within seconds.
2. Open a field dispatch ticket with the route segment and nearest access point.
3. If the span crosses a third-party right-of-way, notify the facilities contact for that segment.
4. Track restoration ETA; re-poll LOS state every 30 minutes until clear.

## 4. Verification

Alarm clears and loss/CRC counters return to baseline on both ends of the restored span within 15 minutes of splice completion.
