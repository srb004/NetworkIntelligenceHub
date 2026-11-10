"use client";

/**
 * Full RCA report, opened from ReportPanel's "Open full report" button:
 * Summary / Evidence / Actions / Timeline / Appendix tabs in a 90vw sheet.
 *
 * Summary is story-first: 3 cards (root cause / resolve now / prevent next
 * time) built from `report.summary`. Evidence shows only evidence cited by
 * the top hypothesis (importance "cited") -- everything else, plus
 * ruled-out/inconclusive hypotheses, the discriminator scorecard, and raw
 * run metadata, lives in the collapsible Appendix tab.
 *
 * Any block's prose may embed raw evidence_id strings inline (LLM prose);
 * `CitationText` (src/components/shared/citation-text.tsx) renders them as
 * clickable `[En]` chips that jump to and briefly highlight the matching
 * card in the Evidence tab (or the Appendix's "Other evidence" section, for
 * an id that isn't cited by the top hypothesis).
 */

import {
  BookOpen,
  FileText,
  GitCommit,
  GitCompare,
  History,
  ShieldCheck,
} from "lucide-react";
import { useMemo, useState } from "react";

import { AgentTimeline } from "@/components/rca/agent-timeline";
import { CollapsibleSection } from "@/components/rca/collapsible-section";
import { DiscriminatorScorecard } from "@/components/rca/discriminator-scorecard";
import { EvidenceCard } from "@/components/rca/evidence-card";
import { ActionCard } from "@/components/rca/action-card";
import { CitationText } from "@/components/shared/citation-text";
import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Tabs, TabsList, TabsPanel, TabsTab } from "@/components/ui/tabs";
import { stripCitationIds } from "@/lib/citations";
import { buildEvidenceOrdinals } from "@/lib/evidence-ordinals";
import type { Evidence, Hypothesis, RCAReport, TraceEvent } from "@/lib/types";

// How long a jumped-to Evidence card stays highlighted after a citation click.
const CITATION_HIGHLIGHT_MS = 1800;

function confidenceVariant(confidence: number): "success" | "warning" | "destructive" {
  if (confidence >= 0.75) return "success";
  if (confidence >= 0.5) return "warning";
  return "destructive";
}

/** Pick a representative icon for one root-cause evidence bullet, by keyword. */
function bulletIcon(text: string) {
  const t = text.toLowerCase();
  if (/compar|control|peer|diverg/.test(t)) return GitCompare;
  if (/baseline|histor|prior|before/.test(t)) return History;
  if (/change|upgrade|rollout|build|deploy|footprint/.test(t)) return GitCommit;
  if (/known issue|knowledge|vendor|runbook|documentation/.test(t)) return BookOpen;
  return FileText;
}

interface ReportModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  report: RCAReport;
  evidence: Record<string, Evidence>;
  trace: TraceEvent[];
}

type AppendixSection = "ruledOut" | "inconclusive" | "scorecard" | "otherEvidence" | "runMetadata";

export function ReportModal({ open, onOpenChange, report, evidence, trace }: ReportModalProps) {
  const ordinals = useMemo(() => buildEvidenceOrdinals(report), [report]);
  const [activeTab, setActiveTab] = useState("summary");
  const [highlightedId, setHighlightedId] = useState<string | null>(null);
  const [openSections, setOpenSections] = useState<Record<AppendixSection, boolean>>({
    ruledOut: true,
    inconclusive: false,
    scorecard: false,
    otherEvidence: false,
    runMetadata: false,
  });

  const toggleSection = (section: AppendixSection) =>
    setOpenSections((prev) => ({ ...prev, [section]: !prev[section] }));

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

  const cited = report.evidence_table.filter((row) => row.importance === "cited");
  const other = report.evidence_table.filter((row) => row.importance === "other");
  const { root_cause: rootCauseBlock, resolve_now: resolveNow, future_prevention: prevention } =
    report.summary;

  const hypothesisCard = (h: Hypothesis, i: number) => (
    <div
      key={`${h.hypothesis_id}-${i}`}
      className="rounded-lg border border-border bg-muted/30 p-3 text-sm"
    >
      <p className="font-semibold">{h.l3_failure_mode}</p>
      <p className="text-muted-foreground">
        <CitationText
          text={h.dismissed_reason ?? h.narrative}
          ordinals={ordinals}
          onCitationClick={handleCitationClick}
        />
      </p>
    </div>
  );

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="w-[90vw] max-w-[90vw]">
        <DialogHeader>
          <DialogTitle className="pr-8 break-words">
            Root cause report — {report.root_cause.l3_failure_mode}
          </DialogTitle>
        </DialogHeader>
        <div className="min-h-0 flex-1 overflow-y-auto px-6 pb-6">
          <Tabs value={activeTab} onValueChange={(value) => setActiveTab(value as string)}>
            <TabsList>
              <TabsTab value="summary">Summary</TabsTab>
              <TabsTab value="evidence">Evidence</TabsTab>
              <TabsTab value="actions">Actions</TabsTab>
              <TabsTab value="timeline">Timeline</TabsTab>
              <TabsTab value="appendix">Appendix</TabsTab>
            </TabsList>

            <TabsPanel value="summary" className="pt-4 text-[15px] leading-[1.6]">
              <div className="grid grid-cols-1 items-stretch gap-4 lg:grid-cols-3">
                <Card className="flex h-full flex-col p-5">
                  <CardHeader className="flex-row items-start justify-between gap-2 space-y-0 px-0">
                    <CardTitle className="min-w-0 text-sm font-semibold text-foreground">
                      Most likely root cause
                    </CardTitle>
                    <Badge variant={confidenceVariant(rootCauseBlock.confidence)} className="shrink-0">
                      {Math.round(rootCauseBlock.confidence * 100)}% confidence
                    </Badge>
                  </CardHeader>
                  <CardContent className="flex flex-1 flex-col gap-3 px-0 text-sm">
                    <p className="break-words">
                      <CitationText
                        text={rootCauseBlock.headline}
                        ordinals={ordinals}
                        onCitationClick={handleCitationClick}
                      />
                    </p>
                    <ul className="flex flex-1 flex-col gap-2">
                      {rootCauseBlock.evidence_bullets.map((bullet, i) => {
                        const Icon = bulletIcon(bullet.text);
                        const chipIds = [...new Set(bullet.evidence_ids)];
                        return (
                          <li
                            key={i}
                            className="flex items-start gap-2.5 rounded-lg border border-border bg-accent/40 p-3"
                          >
                            <Icon className="mt-0.5 size-4 shrink-0 text-primary" />
                            <span className="min-w-0 flex-1 break-words">
                              {stripCitationIds(bullet.text, ordinals)}
                            </span>
                            {chipIds.length > 0 && (
                              <div className="flex shrink-0 flex-wrap items-start justify-end gap-1">
                                {chipIds.map((id) => (
                                  <button
                                    key={id}
                                    type="button"
                                    className="cursor-pointer"
                                    onClick={() => handleCitationClick(id)}
                                  >
                                    <Badge variant="outline">E{ordinals.get(id) ?? "?"}</Badge>
                                  </button>
                                ))}
                              </div>
                            )}
                          </li>
                        );
                      })}
                    </ul>
                  </CardContent>
                </Card>

                <Card className="flex h-full flex-col p-5">
                  <CardHeader className="gap-2 px-0">
                    <CardTitle className="text-sm font-semibold text-foreground">Resolve now</CardTitle>
                    {resolveNow.approver && (
                      <Badge variant="outline" className="w-fit">
                        Approval: {resolveNow.approver}
                      </Badge>
                    )}
                  </CardHeader>
                  <CardContent className="flex flex-1 flex-col gap-3 px-0 text-sm">
                    {resolveNow.action_name ? (
                      <>
                        <p className="text-base font-semibold break-words text-foreground">
                          {resolveNow.action_name}{" "}
                          <span className="font-normal text-muted-foreground">
                            ({resolveNow.action_id})
                          </span>
                        </p>
                        <dl className="flex flex-col gap-2.5">
                          <div className="min-w-0">
                            <dt className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
                              Expected outcome
                            </dt>
                            <dd className="mt-0.5 break-words">
                              <CitationText
                                text={resolveNow.expected_outcome}
                                ordinals={ordinals}
                                onCitationClick={handleCitationClick}
                              />
                            </dd>
                          </div>
                          {resolveNow.verification && (
                            <div className="min-w-0">
                              <dt className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
                                Verified by
                              </dt>
                              <dd className="mt-0.5 break-words text-muted-foreground">
                                {resolveNow.verification}
                              </dd>
                            </div>
                          )}
                          {resolveNow.alternative && (
                            <div className="min-w-0">
                              <dt className="text-xs font-medium tracking-wide text-muted-foreground uppercase">
                                Alternative
                              </dt>
                              <dd className="mt-0.5 break-words text-muted-foreground">
                                {resolveNow.alternative}
                              </dd>
                            </div>
                          )}
                        </dl>
                      </>
                    ) : (
                      <p className="break-words">
                        <CitationText
                          text={resolveNow.expected_outcome || "No eligible action identified; monitor only."}
                          ordinals={ordinals}
                          onCitationClick={handleCitationClick}
                        />
                      </p>
                    )}
                  </CardContent>
                </Card>

                <Card className="flex h-full flex-col p-5">
                  <CardHeader className="px-0">
                    <CardTitle className="text-sm font-semibold text-foreground">
                      Prevent next time
                    </CardTitle>
                  </CardHeader>
                  <CardContent className="flex-1 px-0">
                    <ol className="flex flex-col gap-2">
                      {prevention.bullets.map((bullet, i) => (
                        <li
                          key={i}
                          className="flex items-start gap-2.5 rounded-lg border border-border bg-accent/40 p-3 text-sm"
                        >
                          <ShieldCheck className="mt-0.5 size-4 shrink-0 text-primary" />
                          <span className="min-w-0 flex-1 break-words">
                            <span className="font-semibold text-foreground">{i + 1}. </span>
                            <CitationText
                              text={bullet}
                              ordinals={ordinals}
                              onCitationClick={handleCitationClick}
                            />
                          </span>
                        </li>
                      ))}
                    </ol>
                  </CardContent>
                </Card>
              </div>
            </TabsPanel>

            <TabsPanel value="evidence" className="pt-4">
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                {cited.map((row, idx) => (
                  <EvidenceCard
                    key={`${row.evidence_id}-${idx}`}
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

            <TabsPanel value="appendix" className="mx-auto flex max-w-[75ch] flex-col gap-3 pt-4 text-[15px] leading-[1.6]">
              <CollapsibleSection
                title="Ruled-out alternatives"
                open={openSections.ruledOut}
                onToggle={() => toggleSection("ruledOut")}
              >
                {report.red_herrings.length === 0 ? (
                  <p className="text-sm text-muted-foreground">
                    No ruled-out alternatives on this run.
                  </p>
                ) : (
                  report.red_herrings.map(hypothesisCard)
                )}
              </CollapsibleSection>

              <CollapsibleSection
                title="Inconclusive hypotheses"
                open={openSections.inconclusive}
                onToggle={() => toggleSection("inconclusive")}
              >
                {report.appendix.inconclusive.length === 0 ? (
                  <p className="text-sm text-muted-foreground">No inconclusive hypotheses on this run.</p>
                ) : (
                  report.appendix.inconclusive.map(hypothesisCard)
                )}
              </CollapsibleSection>

              <CollapsibleSection
                title="Discriminator scorecard"
                open={openSections.scorecard}
                onToggle={() => toggleSection("scorecard")}
              >
                <DiscriminatorScorecard results={report.appendix.discriminator_scorecard} />
              </CollapsibleSection>

              <CollapsibleSection
                title="Other evidence"
                open={openSections.otherEvidence}
                onToggle={() => toggleSection("otherEvidence")}
              >
                {other.length === 0 ? (
                  <p className="text-sm text-muted-foreground">No other evidence was gathered this run.</p>
                ) : (
                  <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                    {other.map((row, idx) => (
                      <EvidenceCard
                        key={`${row.evidence_id}-${idx}`}
                        row={row}
                        evidence={evidence[row.evidence_id]}
                        ordinal={ordinals.get(row.evidence_id) ?? 0}
                        isHighlighted={highlightedId === row.evidence_id}
                      />
                    ))}
                  </div>
                )}
              </CollapsibleSection>

              <CollapsibleSection
                title="Run metadata"
                open={openSections.runMetadata}
                onToggle={() => toggleSection("runMetadata")}
              >
                <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs text-muted-foreground">
                  <dt className="font-medium text-foreground">as_of</dt>
                  <dd>{report.appendix.run_metadata.as_of}</dd>
                  <dt className="font-medium text-foreground">incident_id</dt>
                  <dd>{report.appendix.run_metadata.incident_id ?? "(none)"}</dd>
                  <dt className="font-medium text-foreground">ranker_agreement_ratio</dt>
                  <dd>{report.appendix.run_metadata.ranker_agreement_ratio ?? "(n/a)"}</dd>
                  <dt className="font-medium text-foreground">generated_at</dt>
                  <dd>{report.appendix.run_metadata.generated_at}</dd>
                </dl>
              </CollapsibleSection>
            </TabsPanel>
          </Tabs>
        </div>
      </DialogContent>
    </Dialog>
  );
}
