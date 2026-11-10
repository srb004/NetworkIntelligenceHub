# PROC-PROVIDER-ESCALATION - Leased circuit / provider escalation procedure

Transport operations | Leased access circuits (Ethernet/MPLS handoff) | Procedure PE-OPS-02 | Revision A

## 1. When to use

A leased/provider-handoff circuit shows sustained loss or flapping that does not correlate with on-net ring or CSR state.

## 2. Before escalating

- Confirm the circuit's medium and provider from site inventory.
- Rule out an on-net cause: check the local CSR/CPE port counters and compare loss against on-net rings at similar load -- if those rings are clean, the fault likely sits on the provider side.
- Gather a loss/latency time series covering at least one full degradation window.

## 3. Escalation steps

1. Open a ticket with the provider's NOC, citing the circuit ID, affected window, and loss/latency evidence.
2. Request a circuit-level test (loopback or OTDR, as applicable) from the provider.
3. Set a review SLA based on contracted circuit priority (critical access circuits: 4 hours; standard: next business day).
4. Escalate internally to the vendor-management lead if the provider's SLA is missed.

## 4. Verification

| Check | Pass condition |
|---|---|
| Loss/latency | Back to pre-degradation baseline for at least 2 hours |
| Provider ticket | Closed with a stated root cause |
