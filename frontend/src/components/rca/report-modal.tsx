"use client";

/**
 * Full RCA report, opened from ReportPanel's "Open full report" button:
 * Summary / Evidence / Actions / Timeline / Ruled out tabs in a 90vw sheet.
 *
 * The "Ruled out" tab's dismissed-reason text embeds raw evidence_id
 * strings inline (LLM prose); this renders them as clickable `[En]` chips
 * (src/components/shared/citation-text.tsx) that jump to and briefly
 * highlight the matching card in the Evidence tab.
 */

import { useMemo, useState } from "react";

import { AgentTimeline } from "@/components/rca/agent-timeline";
import { DiscriminatorScorecard } from "@/components/rca/discriminator-scorecard";
import { EvidenceCard } from "@/components/rca/evidence-card";
import { ActionCard } from "@/components/rca/action-card";
import { CitationText } from "@/components/shared/citation-text";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Tabs, TabsList, TabsPanel, TabsTab } from "@/components/ui/tabs";
import { buildEvidenceOrdinals } from "@/lib/evidence-ordinals";
import { buildKeyFindings } from "@/lib/key-findings";
import type { Evidence, RCAReport, TraceEvent } from "@/lib/types";

// How long a jumped-to Evidence card stays highlighted after a citation click.
const CITATION_HIGHLIGHT_MS = 1800;

interface ReportModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  report: RCAReport;
  evidence: Record<string, Evidence>;
  trace: TraceEvent[];
}

export function ReportModal({ open, onOpenChange, report, evidence, trace }: ReportModalProps) {
  const keyFindings = buildKeyFindings(report);
  const ordinals = useMemo(() => buildEvidenceOrdinals(report), [report]);
  const [activeTab, setActiveTab] = useState("summary");
  const [highlightedId, setHighlightedId] = useState<string | null>(null);

  const handleCitationClick = (evidenceId: string) => {
    setActiveTab("evidence");
    requestAnimationFrame(() => {
      document.getElementById(`evidence-${evidenceId}`)?.scrollIntoView({
        behavior: "smooth",
        block: "center",
      });
      setHighlightedId(evidenceId);
      setTimeout(() => setHighlightedId(null), CITATION_HIGHLIGHT_MS);
    });
  };

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="w-[90vw] max-w-[90vw]">
        <DialogHeader>
          <DialogTitle>Root cause report — {report.root_cause.l3_failure_mode}</DialogTitle>
        </DialogHeader>
        <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-6">
          <Tabs value={activeTab} onValueChange={(value) => setActiveTab(value as string)}>
            <TabsList>
              <TabsTab value="summary">Summary</TabsTab>
              <TabsTab value="evidence">Evidence</TabsTab>
              <TabsTab value="actions">Actions</TabsTab>
              <TabsTab value="timeline">Timeline</TabsTab>
              <TabsTab value="ruled-out">Ruled out</TabsTab>
            </TabsList>

            <TabsPanel value="summary" className="mx-auto flex max-w-[75ch] flex-col gap-4 pt-4 text-[15px] leading-[1.6]">
              <div>
                <p className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                  Key findings
                </p>
                <ul className="mt-2 flex flex-col gap-1.5">
                  {keyFindings.map((finding, i) => (
                    <li key={i} className="flex gap-2">
                      <span className="mt-1 size-1.5 shrink-0 rounded-full bg-primary" />
                      <span>{finding}</span>
                    </li>
                  ))}
                </ul>
              </div>
              <DiscriminatorScorecard results={report.discriminator_scorecard} />
            </TabsPanel>

            <TabsPanel value="evidence" className="pt-4">
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                {report.evidence_table.map((row) => (
                  <EvidenceCard
                    key={row.evidence_id}
                    row={row}
                    evidence={evidence[row.evidence_id]}
                    ordinal={ordinals.get(row.evidence_id) ?? 0}
                    isHighlighted={highlightedId === row.evidence_id}
                  />
                ))}
              </div>
            </TabsPanel>

            <TabsPanel value="actions" className="mx-auto max-w-[75ch] pt-4 text-[15px] leading-[1.6]">
              <ActionCard recommended={report.recommended_action} rejected={report.rejected_actions} />
            </TabsPanel>

            <TabsPanel value="timeline" className="pt-4">
              <AgentTimeline trace={trace} isRunning={false} />
            </TabsPanel>

            <TabsPanel value="ruled-out" className="mx-auto flex max-w-[75ch] flex-col gap-2 pt-4 text-[15px] leading-[1.6]">
              {report.red_herrings.length === 0 ? (
                <p className="text-sm text-muted-foreground">No red herrings were dismissed on this run.</p>
              ) : (
                report.red_herrings.map((h) => (
                  <div key={h.hypothesis_id} className="rounded-lg border border-border bg-muted/30 p-3 text-sm">
                    <p className="font-semibold">{h.l3_failure_mode}</p>
                    <p className="text-muted-foreground">
                      <CitationText
                        text={h.dismissed_reason ?? h.narrative}
                        ordinals={ordinals}
                        onCitationClick={handleCitationClick}
                      />
                    </p>
                  </div>
                ))
              )}
            </TabsPanel>
          </Tabs>
        </div>
      </DialogContent>
    </Dialog>
  );
}
