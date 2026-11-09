/**
 * One square result card for the Knowledge Base page's grid -- used for both
 * a search hit and a "browse all documents" entry, so the two states share
 * one visual language.
 */

import type { ReactNode } from "react";

import { Badge } from "@/components/ui/badge";
import { Card, CardContent } from "@/components/ui/card";

interface KbResultCardProps {
  docType: string;
  title: string;
  sectionLabel: string;
  snippet: ReactNode;
  date: string;
  onClick: () => void;
}

export function KbResultCard({ docType, title, sectionLabel, snippet, date, onClick }: KbResultCardProps) {
  return (
    <Card
      role="button"
      tabIndex={0}
      onClick={onClick}
      onKeyDown={(e) => {
        if (e.key === "Enter" || e.key === " ") onClick();
      }}
      className="aspect-square min-w-0 cursor-pointer gap-2 overflow-hidden py-3 transition-colors hover:bg-muted/50"
    >
      <CardContent className="flex h-full min-w-0 flex-col gap-1.5 overflow-hidden">
        <div className="flex items-start justify-between gap-2">
          <Badge variant="outline" className="shrink-0">
            {docType}
          </Badge>
          <span className="shrink-0 text-xs text-muted-foreground">{date}</span>
        </div>
        <p className="line-clamp-2 text-sm font-semibold text-foreground">{title}</p>
        <p className="truncate text-xs text-muted-foreground">{sectionLabel}</p>
        <p className="line-clamp-4 flex-1 text-xs text-muted-foreground">{snippet}</p>
      </CardContent>
    </Card>
  );
}
