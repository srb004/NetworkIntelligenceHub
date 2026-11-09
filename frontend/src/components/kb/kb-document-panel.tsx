"use client";

/**
 * Side panel opened from a Knowledge Base result card: the full document,
 * scrolled to the section that matched the search (if any).
 *
 * Data source: GET /api/kb/document/{doc_id} (src/hooks/use-kb-document.ts).
 */

import { X } from "lucide-react";
import { useEffect, useRef } from "react";

import { useKbDocument } from "@/hooks/use-kb-document";
import { useReplayClock } from "@/lib/replay-clock-provider";
import { cn } from "@/lib/utils";

interface DocumentChunk {
  chunk_id: string;
  section_path: string;
  snippet: string;
}

interface KbDocumentPanelProps {
  docId: string;
  matchedSection: string | null;
  onClose: () => void;
}

export function KbDocumentPanel({ docId, matchedSection, onClose }: KbDocumentPanelProps) {
  const { asOf } = useReplayClock();
  const { data, isLoading } = useKbDocument(docId, asOf);
  const chunks = (data?.evidence[0]?.rows ?? []) as unknown as DocumentChunk[];
  const matchedRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!isLoading) {
      matchedRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
    }
  }, [isLoading, docId, matchedSection]);

  return (
    <div className="fixed inset-0 z-50 flex justify-end" role="dialog" aria-modal="true" aria-label={docId}>
      <button
        type="button"
        aria-label="Close document panel"
        onClick={onClose}
        className="absolute inset-0 bg-black/40"
      />
      <div className="relative flex h-full w-full min-w-0 max-w-lg flex-col gap-3 overflow-y-auto border-l border-border bg-card p-5 shadow-xl">
        <div className="flex items-center justify-between gap-2">
          <h2 className="text-sm font-semibold text-foreground">{docId}</h2>
          <button
            type="button"
            onClick={onClose}
            className="flex size-7 items-center justify-center rounded-md text-muted-foreground hover:bg-muted"
          >
            <X className="size-4" />
          </button>
        </div>

        {isLoading && <div className="h-24 animate-pulse rounded-lg bg-muted" />}
        {!isLoading && chunks.length === 0 && (
          <p className="text-sm text-muted-foreground">Document not visible at this replay moment.</p>
        )}

        <div className="flex flex-col gap-3">
          {chunks.map((chunk) => {
            const isMatch = matchedSection != null && chunk.section_path === matchedSection;
            return (
              <div
                key={chunk.chunk_id}
                ref={isMatch ? matchedRef : undefined}
                className={cn(
                  "rounded-lg border p-2",
                  isMatch ? "border-primary bg-primary/5" : "border-border",
                )}
              >
                <p className="mb-1 text-xs font-semibold text-muted-foreground">{chunk.section_path}</p>
                <p className="text-sm whitespace-pre-wrap">{chunk.snippet}</p>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
