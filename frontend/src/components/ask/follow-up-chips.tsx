"use client";

/** Clickable follow-up question chips shown under a finished Ask the Network answer. */

import { Badge } from "@/components/ui/badge";

interface FollowUpChipsProps {
  questions: string[];
  onPick: (question: string) => void;
}

export function FollowUpChips({ questions, onPick }: FollowUpChipsProps) {
  if (questions.length === 0) return null;

  return (
    <div className="flex flex-wrap gap-1.5">
      {questions.map((q, i) => (
        <button key={i} type="button" onClick={() => onPick(q)} className="cursor-pointer">
          <Badge variant="outline" className="hover:bg-muted">
            {q}
          </Badge>
        </button>
      ))}
    </div>
  );
}
