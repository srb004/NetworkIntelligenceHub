"use client";

/** Live/finished tool-call badges for one Ask the Network turn's trace. */

import { Loader2 } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import type { TraceEvent } from "@/lib/types";

interface ToolChip {
  name: string;
  done: boolean;
}

/** Tool name from a `tool_call`/`tool_result` TraceEvent's `message`, e.g. "compare_rings(...)". */
function extractToolName(message: string): string {
  const match = /^([a-zA-Z_][a-zA-Z0-9_]*)\(/.exec(message);
  return match ? match[1] : message;
}

/** Walk the trace in order, pairing each `tool_call` with a later `tool_result`/`error`. */
function buildChips(trace: TraceEvent[]): ToolChip[] {
  const chips: ToolChip[] = [];
  for (const event of trace) {
    if (event.kind === "tool_call") {
      chips.push({ name: extractToolName(event.message), done: false });
    } else if (event.kind === "tool_result" || event.kind === "error") {
      const name = extractToolName(event.message);
      const pending = [...chips].reverse().find((c) => c.name === name && !c.done);
      if (pending) pending.done = true;
    }
  }
  return chips;
}

export function ToolCallChips({ trace }: { trace: TraceEvent[] }) {
  const chips = buildChips(trace);
  if (chips.length === 0) return null;

  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {chips.map((chip, i) => (
        <Badge key={`${chip.name}-${i}`} variant={chip.done ? "outline" : "secondary"}>
          {!chip.done && <Loader2 className="size-3 animate-spin" />}
          {chip.name}
        </Badge>
      ))}
    </div>
  );
}
