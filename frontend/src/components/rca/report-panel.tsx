"use client";

/**
 * The finished RCA report: root cause + confidence, discriminator scorecard,
 * evidence cards, dismissed red herrings, recommended/rejected actions,
 * markdown export.
 */

import { Download } from "lucide-react";

import { ActionCard } from "@/components/rca/action-card";
import { DiscriminatorScorecard } from "@/components/rca/discriminator-scorecard";
import { EvidenceCard } from "@/components/rca/evidence-card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Separator } from "@/components/ui/separator";
import type { Evidence, RCAReport } from "@/lib/types";

function confidenceVariant(confidence: number): "success" | "warning" | "destructive" {
  if (confidence >= 0.75) return "success";
  if (confidence >= 0.5) return "warning";
  return "destructive";
}

function downloadMarkdown(filename: string, content: string) {
  const blob = new Blob([content], { type: "text/markdown" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}

interface ReportPanelProps {
  report: RCAReport;
  evidence: Record<string, Evidence>;
}

export function ReportPanel({ report, evidence }: ReportPanelProps) {
  return (
    <div className="flex flex-col gap-4">
      <Card className="border-l-4 border-l-indigo-500">
        <CardHeader className="flex-row items-start justify-between space-y-0">
          <div>
            <CardTitle className="text-sm text-foreground">
              Root cause: {report.root_cause.l3_failure_mode}
            </CardTitle>
            <p className="mt-1 text-xs text-muted-foreground">
              {report.root_cause.l1_domain} / {report.root_cause.l2_subdomain}
            </p>
          </div>
          <div className="flex items-center gap-2">
            <Badge variant={confidenceVariant(report.root_cause.confidence)}>
              {Math.round(report.root_cause.confidence * 100)}% confidence
            </Badge>
            <Button
              size="sm"
              variant="outline"
              onClick={() => downloadMarkdown(`${report.incident_id ?? "rca"}.md`, report.markdown)}
            >
              <Download className="size-3.5" />
              Export
            </Button>
          </div>
        </CardHeader>
        <CardContent className="flex flex-col gap-2 text-sm">
          <p>{report.summary}</p>
          <p className="text-xs text-muted-foreground">{report.root_cause.narrative}</p>
          {report.customer_impact_summary && (
            <p className="text-xs italic text-muted-foreground">
              Customer impact: {report.customer_impact_summary}
            </p>
          )}
        </CardContent>
      </Card>

      <DiscriminatorScorecard results={report.discriminator_scorecard} />

      <div className="flex flex-col gap-2">
        <p className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
          Evidence
        </p>
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          {report.evidence_table.map((row) => (
            <EvidenceCard key={row.evidence_id} row={row} evidence={evidence[row.evidence_id]} />
          ))}
        </div>
      </div>

      {report.red_herrings.length > 0 && (
        <div className="flex flex-col gap-2">
          <p className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
            Dismissed red herrings
          </p>
          {report.red_herrings.map((h) => (
            <div
              key={h.hypothesis_id}
              className="rounded-lg border border-border bg-muted/30 p-2 text-xs"
            >
              <p className="font-semibold">{h.l3_failure_mode}</p>
              <p className="text-muted-foreground">{h.dismissed_reason ?? h.narrative}</p>
            </div>
          ))}
        </div>
      )}

      <Separator />

      <div>
        <p className="mb-2 text-xs font-semibold tracking-wide text-muted-foreground uppercase">
          Recommended action
        </p>
        <ActionCard recommended={report.recommended_action} rejected={report.rejected_actions} />
      </div>
    </div>
  );
}
