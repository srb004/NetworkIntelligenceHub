# GUIDE-MOBILITY-PARAM-CHANGE - Mobility (handover) parameter change guideline

RAN optimisation | Handover / mobility parameters (A3 offset, CIO, time-to-trigger) | Guideline MP-OPS-06 | Revision A

## 1. Before changing

- Baseline handover success rate (HO SR) and ping-pong rate for every cell in the change scope over at least 7 days.
- A change affecting more than one cell cluster should be piloted on a small, representative subset first -- pilot under representative peak-hour load, not only low-traffic hours, since a parameter that is safe at low-to-moderate load can still destabilise handover once load rises.

## 2. Applying the change

1. Raise a standard change with the specific parameter, old value, new value, and target cell list.
2. Apply outside peak busy hours where possible.
3. Monitor HO SR, ping-pong rate, and RRC re-establishment rate for at least 2 hours post-change.

## 3. Rollback trigger

| Observation | Action |
|---|---|
| HO SR drops below the healthy threshold on any changed cell | Roll back that cell's parameter immediately |
| Ping-pong rate rises sharply with no HO SR change | Investigate before rolling back; may be a tuning overshoot, not a fault |

## 4. Rollback procedure

1. Revert the parameter to its prior recorded value on the affected cell(s).
2. Confirm HO SR recovers within 30 minutes.
3. Log the reverted change and the observed failure mode before attempting any re-tuning.

## 5. Verification

HO SR and ping-pong rate back within the healthy range, sustained for 2 hours, on every cell in scope.
