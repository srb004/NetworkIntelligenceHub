# PROC-OPTIC-CLEAN-CRC - Optical transceiver cleaning and CRC troubleshooting

Transport engineering | SFP/SFP+ optical transceivers and patch connectors | Procedure OP-OPS-07 | Revision A

## 1. Recognising a dirty/degraded optic

- Rising CRC error counters and/or declining received optical power on one link, with no loss-of-signal and no alarm on the peer end, points to a dirty connector or a degrading transceiver rather than a cut or hardware failure.
- Compare received power against the transceiver's rated sensitivity; a level within spec but trending down over days is an early-warning sign worth scheduling, not an emergency.

## 2. Triage

| Observation | Likely cause |
|---|---|
| Rising CRC, stable received power | Dirty connector / contamination |
| Rising CRC, declining received power | Degrading transceiver |
| LOS on the far end | Not this procedure -- see RB-FIBER-CUT-RESPONSE |

## 3. Cleaning procedure

1. Take the port out of service if protection/redundancy allows a clean switch; otherwise schedule a maintenance window.
2. Clean the connector end-face with an approved fiber-cleaning tool; inspect under a fiber scope before reconnecting.
3. Reseat the transceiver; verify received power returns to the expected range for that cable length/loss budget.
4. If CRC errors persist after cleaning, replace the transceiver.

## 4. Verification

CRC error counters stop incrementing and received optical power is stable within spec for 24 hours.
