/**
 * One KPI tile for the Overview page's top row: label, big number, status
 * chip, a delta vs the same hour yesterday, and a 6h sparkline.
 *
 * Where this sits in the flow: GET /api/overview's `kpis`/`history` fields
 * (src/hooks/use-overview.ts) -> [this component], in src/app/page.tsx.
 */

import type { LucideIcon } from "lucide-react";

import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { cn } from "@/lib/utils";

export type KpiStatus = "healthy" | "degraded" | "critical" | "neutral";

const STATUS_CHIP: Record<Exclude<KpiStatus, "neutral">, { label: string; className: string }> = {
  healthy: { label: "Normal", className: "bg-healthy/15 text-healthy" },
  degraded: { label: "Watch", className: "bg-warning/15 text-warning" },
  critical: { label: "Critical", className: "bg-critical/15 text-critical" },
};

interface KpiCardProps {
  icon: LucideIcon;
  label: string;
  value: string;
  subtext?: string;
  status?: KpiStatus;
  /** Raw current reading, for the delta vs `previousValue` -- null while loading. */
  numericValue?: number | null;
  /** Same metric at the same hour yesterday, from `KpiHistory.yesterday_*`. */
  previousValue?: number | null;
  /** Trailing-6h hourly sparkline, oldest first, from `KpiHistory.*_sparkline`. */
  sparkline?: (number | null)[];
}

/** Tiny inline sparkline -- deliberately plain SVG, not a charting lib, for one thin trend line. */
function Sparkline({ points }: { points: (number | null)[] }) {
  const known = points.filter((p): p is number => p !== null);
  if (known.length < 2) return null;

  const width = 64;
  const height = 24;
  const min = Math.min(...known);
  const max = Math.max(...known);
  const span = max - min || 1;
  const step = width / (points.length - 1);

  const coords = points
    .map((p, i) => (p === null ? null : `${i * step},${height - ((p - min) / span) * height}`))
    .filter((c): c is string => c !== null);

  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="h-6 w-16 shrink-0 text-primary/70">
      <polyline points={coords.join(" ")} fill="none" stroke="currentColor" strokeWidth="1.5" />
    </svg>
  );
}

/** ▲/▼ + % vs `previousValue`. Every KPI here is "lower is better", so a rise is coloured as bad. */
function Delta({ current, previous }: { current: number; previous: number }) {
  if (previous === 0) return null;
  const changePct = ((current - previous) / previous) * 100;
  if (Math.abs(changePct) < 0.05) {
    return <span className="text-xs text-muted-foreground">Flat vs yesterday</span>;
  }
  const rising = changePct > 0;
  return (
    <span className={cn("text-xs font-medium", rising ? "text-critical" : "text-healthy")}>
      {rising ? "▲" : "▼"} {Math.abs(changePct).toFixed(0)}% vs yesterday
    </span>
  );
}

export function KpiCard({
  icon: Icon,
  label,
  value,
  subtext,
  status = "neutral",
  numericValue,
  previousValue,
  sparkline,
}: KpiCardProps) {
  const chip = status === "neutral" ? null : STATUS_CHIP[status];

  return (
    <Card className="min-h-[148px] gap-3 py-5">
      <CardHeader className="flex-row items-start justify-between space-y-0">
        <p className="text-xs font-medium tracking-wide text-muted-foreground uppercase">{label}</p>
        <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary">
          <Icon className="size-4" />
        </span>
      </CardHeader>
      <CardContent className="flex flex-1 flex-col justify-between gap-2">
        <div className="flex items-end justify-between gap-2">
          <div className="flex flex-col gap-1.5">
            <div className="text-2xl font-semibold tracking-tight tabular-nums text-foreground">
              {value}
            </div>
            {chip && (
              <span
                className={cn(
                  "w-fit rounded-full px-2 py-0.5 text-[0.7rem] font-medium",
                  chip.className,
                )}
              >
                {chip.label}
              </span>
            )}
          </div>
          {sparkline && <Sparkline points={sparkline} />}
        </div>
        <div className="flex flex-col gap-0.5">
          {numericValue != null && previousValue != null && (
            <Delta current={numericValue} previous={previousValue} />
          )}
          {subtext && <p className="text-xs text-muted-foreground">{subtext}</p>}
        </div>
      </CardContent>
    </Card>
  );
}
