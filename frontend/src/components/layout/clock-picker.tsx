"use client";

/**
 * Replay clock picker: a demo-moment preset dropdown plus a custom datetime input.
 *
 * Where this sits in the flow:
 *   src/lib/replay-clock-provider.tsx (as_of state) -> [this component] ->
 *   src/components/layout/topbar.tsx.
 */

import { Clock } from "lucide-react";

import { useReplayClock } from "@/lib/replay-clock-provider";

/** "2026-10-30T19:15:00" -> "2026-10-30T19:15" (datetime-local has no seconds). */
function toInputValue(isoLocal: string): string {
  return isoLocal.slice(0, 16);
}

export function ClockPicker() {
  const { asOf, setAsOf, demoMoments, isLoading } = useReplayClock();

  if (isLoading || !asOf) {
    return <div className="h-8 w-56 animate-pulse rounded-lg bg-muted" />;
  }

  const activePreset = demoMoments.find((m) => m.as_of === asOf);

  return (
    <div className="flex items-center gap-2 rounded-lg border border-border bg-background px-2 py-1">
      <Clock className="size-4 shrink-0 text-muted-foreground" />
      <select
        aria-label="Demo moment preset"
        className="bg-transparent text-sm outline-none"
        value={activePreset?.key ?? "custom"}
        onChange={(event) => {
          const moment = demoMoments.find((m) => m.key === event.target.value);
          if (moment) setAsOf(moment.as_of);
        }}
      >
        <option value="custom" disabled>
          {activePreset ? "Demo moment" : "Custom"}
        </option>
        {demoMoments.map((moment) => (
          <option key={moment.key} value={moment.key} title={moment.description}>
            {moment.label}
          </option>
        ))}
      </select>
      <input
        aria-label="Custom replay as_of"
        type="datetime-local"
        className="bg-transparent text-sm outline-none [color-scheme:light] dark:[color-scheme:dark]"
        value={toInputValue(asOf)}
        onChange={(event) => {
          if (event.target.value) setAsOf(`${event.target.value}:00`);
        }}
      />
    </div>
  );
}
