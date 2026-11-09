/**
 * Friendly labels for the 3 canonical saved demo runs (see `just save-demo-runs`);
 * any other saved run name (debug timestamps, ad hoc saves) is shown as its raw
 * stem in the Root Cause AI "play a saved run" dropdown.
 */
export const DEMO_RUN_LABELS: Record<string, string> = {
  "concert-night": "Concert Night — Riverside Degrading",
  "steering-decision": "Steering Decision — Traffic Steering Rejected",
  "early-warning": "Early Warning — Care Reports, 28 Oct",
};

export function friendlyRunName(stem: string): string {
  return DEMO_RUN_LABELS[stem] ?? stem;
}
