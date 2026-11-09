"use client";

/** Renders prose with embedded evidence_id citations as clickable `[En]` chips. */

import { Badge } from "@/components/ui/badge";
import { splitTextWithCitations } from "@/lib/citations";

interface CitationTextProps {
  text: string;
  ordinals: Map<string, number>;
  onCitationClick: (evidenceId: string) => void;
}

export function CitationText({ text, ordinals, onCitationClick }: CitationTextProps) {
  const segments = splitTextWithCitations(text, ordinals);

  return (
    <>
      {segments.map((segment, i) => {
        if (segment.kind === "text") return segment.text;
        const ordinal = ordinals.get(segment.evidenceId!);
        return (
          <button
            key={i}
            type="button"
            className="mx-0.5 cursor-pointer align-baseline"
            onClick={() => onCitationClick(segment.evidenceId!)}
          >
            <Badge variant="outline">E{ordinal}</Badge>
          </button>
        );
      })}
    </>
  );
}
