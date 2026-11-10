"use client";

/** One evidence card: summary, mini table, source tables / time window, verdict badge. */

import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";
import type { Evidence, EvidenceRow, Verdict } from "@/lib/types";

const VERDICT_VARIANT: Record<Verdict, "success" | "destructive" | "secondary"> = {
  supports: "success",
  contradicts: "destructive",
  neutral: "secondary",
};

interface EvidenceCardProps {
  row: EvidenceRow;
  evidence?: Evidence;
  /** This card's E1/E2/... number, matching the Appendix tab's citation chips. */
  ordinal?: number;
  /** Briefly highlighted after a citation chip scrolls here. */
  isHighlighted?: boolean;
}

export function EvidenceCard({ row, evidence, ordinal, isHighlighted }: EvidenceCardProps) {
  const [expanded, setExpanded] = useState(false);
  const previewRows = evidence?.rows.slice(0, 3) ?? [];
  const columns = evidence?.columns ?? [];

  return (
    <Card
      id={`evidence-${row.evidence_id}`}
      className={cn(isHighlighted && "ring-2 ring-primary transition-shadow")}
    >
      <CardHeader className="flex-row items-start justify-between gap-2 space-y-0">
        <div className="min-w-0">
          <CardTitle className="truncate text-sm text-foreground">{row.title}</CardTitle>
          <p className="mt-1 truncate text-xs text-muted-foreground">{row.tool_name}</p>
        </div>
        <div className="flex shrink-0 items-center gap-1.5">
          {!!ordinal && <Badge variant="secondary">E{ordinal}</Badge>}
          {row.verdict && (
            <Badge variant={VERDICT_VARIANT[row.verdict]}>{row.verdict}</Badge>
          )}
        </div>
      </CardHeader>
      <CardContent className="flex flex-col gap-2 text-sm">
        <p>{row.summary}</p>
        {evidence && columns.length > 0 && previewRows.length > 0 && (
          <div className="overflow-x-auto rounded-md border border-border">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-border bg-muted/50">
                  {columns.map((col) => (
                    <th key={col} className="px-2 py-1 font-medium whitespace-nowrap">
                      {col}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {previewRows.map((r, i) => (
                  <tr key={i} className="border-b border-border/60 last:border-0">
                    {columns.map((col) => (
                      <td key={col} className="px-2 py-1 whitespace-nowrap">
                        {String(r[col] ?? "—")}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {evidence && (
          <button
            type="button"
            className="self-start text-xs text-primary hover:underline"
            onClick={() => setExpanded((e) => !e)}
          >
            {expanded ? "Hide details" : "Source / time window"}
          </button>
        )}
        {expanded && evidence && (
          <div className="text-xs text-muted-foreground">
            <p>Source: {evidence.source_tables.join(", ")}</p>
            {evidence.time_window && (
              <p>
                Window: {evidence.time_window.start} → {evidence.time_window.end}
              </p>
            )}
            {evidence.query_id && <p>Query: {evidence.query_id}</p>}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
