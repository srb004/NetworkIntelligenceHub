import type { Evidence, RCAReport } from "@/lib/types";

/**
 * sessionStorage key the condensed report panel's "Export PDF" button writes
 * {report, evidence} to, and `/rca/report/print` reads back -- the print
 * route is a separate page (no props), and `window.open` on the same origin
 * clones sessionStorage into the new tab, so no backend round-trip is needed.
 */
export const PRINT_REPORT_STORAGE_KEY = "nih-rca-print-report";

export interface PrintReportPayload {
  report: RCAReport;
  evidence: Record<string, Evidence>;
}
