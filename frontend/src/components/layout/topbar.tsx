"use client";

/** Top bar: product name, replay clock picker, and the light/dark toggle. */

import { ClockPicker } from "@/components/layout/clock-picker";
import { OfflineBadge } from "@/components/layout/offline-badge";
import { ThemeToggle } from "@/components/layout/theme-toggle";

export function Topbar() {
  return (
    <header className="flex h-14 shrink-0 items-center justify-between border-b border-border bg-background px-4">
      <span className="text-sm font-medium text-muted-foreground">
        AI multi-agent root cause analysis for network outages
      </span>
      <div className="flex items-center gap-3">
        <OfflineBadge />
        <ClockPicker />
        <ThemeToggle />
      </div>
    </header>
  );
}
