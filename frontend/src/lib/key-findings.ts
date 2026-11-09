/**
 * Derives 3-5 scannable "key findings" bullets from an already-complete
 * RCAReport, for the report Summary tab -- no new backend field, purely a
 * client-side restructuring of fields the report already carries, so nothing
 * here is invented beyond what the agents themselves produced.
 */

import type { RCAReport } from "@/lib/types";

const MAX_FINDINGS = 5;

export function buildKeyFindings(report: RCAReport): string[] {
  const findings: string[] = [];

  findings.push(`Root cause: ${report.root_cause.l3_failure_mode} — ${report.root_cause.narrative}`);

  const topSupportingEvidence = report.evidence_table.find((row) => row.verdict === "supports");
  if (topSupportingEvidence) {
    findings.push(topSupportingEvidence.summary);
  }

  if (report.discriminator_scorecard.length > 0) {
    const supports = report.discriminator_scorecard.filter((d) => d.verdict === "supports").length;
    const contradicts = report.discriminator_scorecard.filter((d) => d.verdict === "contradicts").length;
    findings.push(
      `${supports} of ${report.discriminator_scorecard.length} candidate failure modes are supported by the evidence` +
        (contradicts > 0 ? `, ${contradicts} contradicted` : "") +
        ".",
    );
  }

  if (report.customer_impact_summary) {
    findings.push(`Customer impact: ${report.customer_impact_summary}`);
  }

  if (report.recommended_action) {
    findings.push(
      `Recommended: ${report.recommended_action.action_name} (approval required: ${report.recommended_action.approval_required}).`,
    );
  }

  return findings.slice(0, MAX_FINDINGS);
}
