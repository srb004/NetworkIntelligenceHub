"use client";

/** Clickable sample questions that seed the Knowledge Base search box. */

import { Badge } from "@/components/ui/badge";

const SAMPLE_QUESTIONS = [
  "Known issues in CSR-OS 7.5.0",
  "How to roll back router software",
  "Preconditions for traffic steering",
  "Past incidents at stadium events",
  "What to do about a sleeping cell",
  "GNSS holdover expired",
];

export function KbSampleQuestionChips({ onPick }: { onPick: (question: string) => void }) {
  return (
    <div className="flex flex-wrap gap-1.5">
      {SAMPLE_QUESTIONS.map((question) => (
        <button key={question} type="button" onClick={() => onPick(question)} className="cursor-pointer">
          <Badge variant="outline" className="hover:bg-muted">
            {question}
          </Badge>
        </button>
      ))}
    </div>
  );
}
