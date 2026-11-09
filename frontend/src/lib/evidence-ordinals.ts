import type { RCAReport } from "@/lib/types";

/**
 * Maps each evidence_id to its E1/E2/... ordinal, in `report.evidence_table`'s
 * existing (first-cited) order. Shared by the citation-chip renderer and the
 * Evidence tab's own cards so the two numbering schemes can never drift.
 */
export function buildEvidenceOrdinals(report: RCAReport): Map<string, number> {
  const ordinals = new Map<string, number>();
  report.evidence_table.forEach((row, i) => ordinals.set(row.evidence_id, i + 1));
  return ordinals;
}
