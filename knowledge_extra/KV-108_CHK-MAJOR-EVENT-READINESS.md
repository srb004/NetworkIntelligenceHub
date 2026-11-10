# CHK-MAJOR-EVENT-READINESS - Major-event network readiness checklist

NOC | Venue-proximate sites ahead of a large scheduled event | Checklist EV-OPS-08 | Revision A

## 1. T-7 days

- Confirm the event calendar entry (venue, expected attendance, start/end time) is loaded and visible to triage.
- Pull venue-cluster transport utilisation from the last comparable event at a similar attendance level; identify any ring/CSR that ran above 70% backhaul utilisation.
- For any ring projected to run hot: request temporary backhaul headroom, or confirm an alternate path exists, before the event -- not during it.

## 2. T-48 hours

- Re-check PRB forecast for venue-cluster cells; request temporary capacity if forecast exceeds the high-load informational threshold for more than an hour.
- Confirm traffic-steering preconditions are already satisfied for the intended steering targets -- target neighbours' PRB and backhaul headroom, and no open transport alarms on target CSRs. Do not assume a steering target that is fine at low traffic will stay fine once it also absorbs offloaded load.
- Freeze non-essential changes on venue-cluster sites from this point.

## 3. During the event

| Observation | Action |
|---|---|
| Elevated PRB, stable drop rate | Expected; no action |
| Utilisation and loss/drop rate rising together | Prefer the steering/capacity playbooks over a speculative hardware or software change made under time pressure |

Monitor the venue-cluster dashboard at least every 15 minutes.

## 4. After the event

- Record peak utilisation, drop rate, and care contacts per site for the next event's T-7 baseline.
- Revert any temporary steering/capacity measures once load returns to normal.
