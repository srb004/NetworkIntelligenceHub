# tests/eval/

RCA evaluation harness: scores agent root-cause and action-recommendation output against the
answer key.

## What will live here

- Harness code that runs the replay scenarios `RS-01`..`RS-07` (from
  `qih_telecom_synthetic_v1/eval/replay_scenarios.csv`) through the agent graph at the
  scenario's `as_of` time.
- Scoring against `qih_telecom_synthetic_v1/eval/ground_truth_incidents.csv`: correct root
  cause (L1/L2/L3+object), correct action, and avoided-unsafe-action checks.

This is the **only** code in the repo allowed to read `qih_telecom_synthetic_v1/eval/` — see
CLAUDE.md §2, rule 2. Agents, tools, prompts, and the portal must never read it.

## Filled in by

**M5** (LangGraph multi-agent RCA + eval harness).
