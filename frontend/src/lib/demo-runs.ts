/**
 * Friendly labels for the 3 canonical saved demo runs (see `just save-demo-runs`);
 * any other saved run name (debug timestamps, ad hoc saves) is shown as its raw
 * stem in the Root Cause AI "play a saved run" dropdown.
 */
export const DEMO_RUN_LABELS: Record<string, string> = {
  "concert-night": "Incident analysis — Riverside East, 30 Oct 19:15",
  "steering-decision": "Remediation decision — traffic steering, 30 Oct 21:15",
  "early-warning": "Early warning — Riverside East, 28 Oct 21:30",
};

export function friendlyRunName(stem: string): string {
  return DEMO_RUN_LABELS[stem] ?? stem;
}
