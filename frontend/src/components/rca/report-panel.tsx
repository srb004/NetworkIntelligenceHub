"use client";

/**
 * Condensed RCA report: root cause + confidence, the story-first summary's
 * headline and evidence bullets, and an "Open full report" button that opens
 * ReportModal (Summary/Evidence/Actions/Timeline/Appendix tabs) for the full
 * read. Keeps the default view scannable without a wall of evidence/actions
 * text; the modal is where the detail (and every citation chip) lives.
 */

import { Download, Maximize2 } from "lucide-react";
import { useState } from "react";

import { ReportModal } from "@/components/rca/report-modal";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { Evidence, RCAReport, TraceEvent } from "@/lib/types";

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
  trace: TraceEvent[];
}

export function ReportPanel({ report, evidence, trace }: ReportPanelProps) {
  const [modalOpen, setModalOpen] = useState(false);
  const previewLines = [
    report.summary.root_cause.headline,
    ...report.summary.root_cause.evidence_bullets.map((bullet) => bullet.text),
  ];

  return (
    <div className="mx-auto flex max-w-[75ch] flex-col gap-4 text-[15px] leading-[1.6]">
      <Card className="border-l-4 border-l-primary">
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
        <CardContent className="flex flex-col gap-3 text-sm">
          <ul className="flex flex-col gap-1.5 text-sm">
            {previewLines.map((line, i) => (
              <li key={i} className="flex gap-2">
                <span className="mt-1 size-1.5 shrink-0 rounded-full bg-primary" />
                <span>{line}</span>
              </li>
            ))}
          </ul>
        </CardContent>
      </Card>

      <Button className="w-fit" onClick={() => setModalOpen(true)}>
        <Maximize2 className="size-3.5" />
        Open full report
      </Button>

      <ReportModal
        open={modalOpen}
        onOpenChange={setModalOpen}
        report={report}
        evidence={evidence}
        trace={trace}
      />
    </div>
  );
}
