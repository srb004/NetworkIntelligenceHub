"use client";

/** A disclosure Card used by the RCA page's left rail (Investigate / Agent trace). */

import { ChevronDown } from "lucide-react";
import type { ReactNode } from "react";

import { Card, CardContent } from "@/components/ui/card";
import { cn } from "@/lib/utils";

interface CollapsibleSectionProps {
  title: string;
  open: boolean;
  onToggle: () => void;
  children: ReactNode;
}

export function CollapsibleSection({ title, open, onToggle, children }: CollapsibleSectionProps) {
  return (
    <Card className="h-fit gap-0 py-0">
      <button
        type="button"
        onClick={onToggle}
        className="flex w-full items-center justify-between px-5 py-3 text-sm font-medium text-foreground"
      >
        {title}
        <ChevronDown className={cn("size-4 text-muted-foreground transition-transform", open && "rotate-180")} />
      </button>
      {open && <CardContent className="flex flex-col gap-3 pt-0 pb-5">{children}</CardContent>}
    </Card>
  );
}
