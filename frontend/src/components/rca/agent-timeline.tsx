"use client";

/** Live agent trace, grouped by agent/node, with an icon per event kind. */

import {
  AlertCircle,
  CheckCircle2,
  Hammer,
  Lightbulb,
  Loader2,
  ListChecks,
  PlayCircle,
  Wrench,
} from "lucide-react";
import { useState } from "react";

import { cn } from "@/lib/utils";
import type { TraceEvent, TraceEventKind } from "@/lib/types";

const KIND_ICON: Record<TraceEventKind, React.ComponentType<{ className?: string }>> = {
  started: PlayCircle,
  tool_call: Wrench,
  tool_result: Hammer,
  finding: Lightbulb,
  decision: ListChecks,
  completed: CheckCircle2,
  error: AlertCircle,
};

const KIND_COLOR: Record<TraceEventKind, string> = {
  started: "text-muted-foreground",
  tool_call: "text-primary",
  tool_result: "text-primary",
  finding: "text-warning",
  decision: "text-primary",
  completed: "text-healthy",
  error: "text-destructive",
};

interface AgentGroup {
  node: string;
  events: TraceEvent[];
}

function groupByNode(trace: TraceEvent[]): AgentGroup[] {
  const groups: AgentGroup[] = [];
  for (const event of trace) {
    const last = groups[groups.length - 1];
    if (last && last.node === event.node) {
      last.events.push(event);
    } else {
      groups.push({ node: event.node, events: [event] });
    }
  }
  return groups;
}

function EventRow({ event }: { event: TraceEvent }) {
  const [expanded, setExpanded] = useState(false);
  const Icon = KIND_ICON[event.kind];
  const isLong = event.message.length > 140;

  return (
    <li className="flex min-w-0 flex-col gap-0.5 py-1">
      <div className="flex min-w-0 items-start gap-2">
        <Icon className={cn("mt-0.5 size-3.5 shrink-0", KIND_COLOR[event.kind])} />
        <button
          type="button"
          onClick={() => isLong && setExpanded((e) => !e)}
          className={cn(
            "min-w-0 flex-1 text-left text-xs break-words text-foreground/90",
            isLong && "cursor-pointer hover:underline",
          )}
        >
          {expanded || !isLong ? event.message : `${event.message.slice(0, 140)}…`}
        </button>
      </div>
      {event.kind === "tool_result" && event.conclusion && (
        <p className="min-w-0 pl-[22px] text-[11px] break-words text-muted-foreground">
          {event.conclusion}
        </p>
      )}
    </li>
  );
}

export function AgentTimeline({ trace, isRunning }: { trace: TraceEvent[]; isRunning: boolean }) {
  if (trace.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        No trace yet — run an investigation or play a saved run.
      </p>
    );
  }

  const groups = groupByNode(trace);

  return (
    <ol className="flex flex-col gap-3">
      {groups.map((group, idx) => {
        const isLastGroup = idx === groups.length - 1;
        const lastEvent = group.events[group.events.length - 1];
        const groupRunning =
          isRunning && isLastGroup && lastEvent.kind !== "completed" && lastEvent.kind !== "error";
        return (
          <li key={`${group.node}-${idx}`} className="rounded-lg border border-border p-2">
            <div className="flex items-center gap-2 pb-1 text-xs font-semibold tracking-wide text-foreground uppercase">
              {group.node.replaceAll("_", " ")}
              {groupRunning && <Loader2 className="size-3 animate-spin text-muted-foreground" />}
            </div>
            <ul>
              {group.events.map((event, eventIdx) => (
                <EventRow key={eventIdx} event={event} />
              ))}
            </ul>
          </li>
        );
      })}
    </ol>
  );
}
