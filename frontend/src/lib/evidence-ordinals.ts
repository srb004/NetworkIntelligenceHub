import type { RCAReport } from "@/lib/types";

/**
 * Maps each evidence_id to its E1/E2/... ordinal. The backend now assigns
 * `EvidenceRow.ordinal` once (cited evidence first) so every tab and the
 * markdown export agree on the same number -- this is a thin passthrough,
 * not a derivation, kept as one function so the citation-chip renderer and
 * the Evidence tab's own cards can never drift from each other.
 */
export function buildEvidenceOrdinals(report: RCAReport): Map<string, number> {
  return new Map(report.evidence_table.map((row) => [row.evidence_id, row.ordinal]));
}
