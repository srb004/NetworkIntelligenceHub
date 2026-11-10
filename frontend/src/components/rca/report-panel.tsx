"use client";

/**
 * Condensed RCA report: root cause + confidence, the story-first summary's
 * headline and evidence bullets, and an "Open full report" button that opens
 * ReportModal (Summary/Evidence/Actions/Timeline/Appendix tabs) for the full
 * read. Keeps the default view scannable without a wall of evidence/actions
 * text; the modal is where the detail (and every citation chip) lives.
 */

import { ChevronDown, FileDown, Maximize2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";

import { ReportModal } from "@/components/rca/report-modal";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { PRINT_REPORT_STORAGE_KEY } from "@/lib/rca-print-storage";
import type { Evidence, RCAReport, TraceEvent } from "@/lib/types";

function confidenceVariant(confidence: number): "success" | "warning" | "destructive" {
  if (confidence >= 0.75) return "success";
  if (confidence >= 0.5) return "warning";
  return "destructive";
}

/** A plain, client-friendly download filename -- never the internal CAND-... incident id. */
function reportFilename(report: RCAReport): string {
  const slug = report.root_cause.l3_failure_mode
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/(^-|-$)/g, "");
  const date = report.appendix.run_metadata.as_of.slice(0, 10);
  return `rca-report-${slug}-${date}.md`;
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

/** Stash {report, evidence} for the print route (a separate page, no props) and open it. */
function openPrintReport(report: RCAReport, evidence: Record<string, Evidence>) {
  try {
    // localStorage, not sessionStorage: a tab opened with "noopener" starts with an
    // EMPTY sessionStorage, so the print page found no report (bug seen 10 Nov).
    localStorage.setItem(PRINT_REPORT_STORAGE_KEY, JSON.stringify({ report, evidence }));
  } catch {
    // Private-browsing/storage-disabled: the print page shows its own empty state.
  }
  window.open("/rca/report/print", "_blank", "noopener");
}

interface ReportPanelProps {
  report: RCAReport;
  evidence: Record<string, Evidence>;
  trace: TraceEvent[];
}

export function ReportPanel({ report, evidence, trace }: ReportPanelProps) {
  const [modalOpen, setModalOpen] = useState(false);
  const [exportMenuOpen, setExportMenuOpen] = useState(false);
  const exportMenuRef = useRef<HTMLDivElement>(null);
  const previewLines = [
    report.summary.root_cause.headline,
    ...report.summary.root_cause.evidence_bullets.map((bullet) => bullet.text),
  ];

  useEffect(() => {
    if (!exportMenuOpen) return;
    const closeOnOutsideClick = (e: MouseEvent) => {
      if (!exportMenuRef.current?.contains(e.target as Node)) setExportMenuOpen(false);
    };
    document.addEventListener("mousedown", closeOnOutsideClick);
    return () => document.removeEventListener("mousedown", closeOnOutsideClick);
  }, [exportMenuOpen]);

  return (
    <div className="mx-auto flex max-w-[75ch] flex-col gap-4 text-[15px] leading-[1.6]">
      <Card className="border-l-4 border-l-primary">
        <CardHeader className="flex-row items-start justify-between gap-2 space-y-0">
          <div className="min-w-0">
            <CardTitle className="truncate text-sm text-foreground">
              Root cause: {report.root_cause.l3_failure_mode}
            </CardTitle>
            <p className="mt-1 truncate text-xs text-muted-foreground">
              {report.root_cause.l1_domain} / {report.root_cause.l2_subdomain}
            </p>
          </div>
          <div className="flex shrink-0 items-center gap-2">
            <Badge variant={confidenceVariant(report.root_cause.confidence)} className="shrink-0">
              {Math.round(report.root_cause.confidence * 100)}% confidence
            </Badge>
            <div ref={exportMenuRef} className="relative shrink-0">
              <div className="flex">
                <Button
                  size="sm"
                  variant="outline"
                  className="rounded-r-none border-r-0"
                  onClick={() => openPrintReport(report, evidence)}
                >
                  <FileDown className="size-3.5" />
                  Export PDF
                </Button>
                <Button
                  size="sm"
                  variant="outline"
                  className="rounded-l-none px-1.5"
                  aria-label="More export options"
                  onClick={() => setExportMenuOpen((o) => !o)}
                >
                  <ChevronDown className="size-3.5" />
                </Button>
              </div>
              {exportMenuOpen && (
                <div className="absolute top-full right-0 z-10 mt-1 w-40 rounded-md border border-border bg-popover py-1 shadow-[var(--shadow-card)]">
                  <button
                    type="button"
                    className="w-full px-3 py-1.5 text-left text-xs text-popover-foreground hover:bg-muted"
                    onClick={() => {
                      downloadMarkdown(reportFilename(report), report.markdown);
                      setExportMenuOpen(false);
                    }}
                  >
                    Download .md
                  </button>
                </div>
              )}
            </div>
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
