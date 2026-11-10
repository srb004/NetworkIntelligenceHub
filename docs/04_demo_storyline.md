# 04 · Demo storyline (draft, about 5 minutes)

**Hook (30 s):** "Friday night, a sell-out arena concert, 20,000 fans. Sessions are dropping around the venue.
Everyone says capacity. What if the network could tell you the real cause six hours before the vendor did?"

| # | Portal section | What we show | Message |
|---|---|---|---|
| 1 | Network Overview | Replay clock set to 30 Oct ~18:30; KPI cards turn amber; drop rate and loss rising around Riverside | One pane of glass for network health |
| 2 | BI Dashboards | Power BI: venue cluster PRB high, transport loss on the Riverside East ring | Live BI on Databricks; it *looks* like capacity |
| 3 | Root Cause AI | Open the incident at 19:15 → agents fan out live (RAN, transport, change, events, weather, knowledge) | Agents do in 60 s what takes a NOC team hours |
| 4 | Evidence | Control group: R3 loses packets, R4 at the same load does not; the same R3 routers had no loss at the 17 Oct concert; the only change is CHG-1027-014 (CSR-OS 7.5.0); KI-7712 in the vendor release notes; similar past incident KV-004 | Evidence-backed, cited reasoning |
| 5 | Ruled-out alternatives dismissed | Thunderstorm watch, MKC044 mains failure, high PRB | Doesn't jump to conclusions |
| 6 | Action arbitration | Steering rejected (targets MKC025/027 share the defective ring); recommend rollback ACT-CSR-RB-01 or QoS workaround; requires transport engineer sign-off → Approve | Safe, human-in-the-loop autonomy (TM Forum L4 path) |
| 7 | Catch it early (optional) | Replay 28 Oct: weak signal on 7.5.0 routers flagged before the sell-out | Proactive, not reactive |
| 8 | Ask the Network | "Which other routers run 7.5.0?" → Northgate pilots exposed | Blast-radius awareness |
| 9 | Close | Other replays (fiber cut, config change, power) answered correctly; metrics slide | Generalises across failure types |

Key outcome: the action arbiter rejecting the "obvious" steering fix with a clear reason.
