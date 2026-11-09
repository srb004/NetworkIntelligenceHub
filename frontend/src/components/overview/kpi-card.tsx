/** One KPI tile for the Overview page's top row. */

import type { LucideIcon } from "lucide-react";

import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { cn } from "@/lib/utils";

export type KpiStatus = "healthy" | "degraded" | "critical" | "neutral";

const STATUS_RING: Record<KpiStatus, string> = {
  healthy: "border-l-emerald-500",
  degraded: "border-l-amber-500",
  critical: "border-l-red-500",
  neutral: "border-l-border",
};

const STATUS_TEXT: Record<KpiStatus, string> = {
  healthy: "text-emerald-600 dark:text-emerald-400",
  degraded: "text-amber-600 dark:text-amber-400",
  critical: "text-red-600 dark:text-red-400",
  neutral: "text-foreground",
};

interface KpiCardProps {
  icon: LucideIcon;
  label: string;
  value: string;
  subtext?: string;
  status?: KpiStatus;
}

export function KpiCard({ icon: Icon, label, value, subtext, status = "neutral" }: KpiCardProps) {
  return (
    <Card className={cn("border-l-4", STATUS_RING[status])}>
      <CardHeader className="flex-row items-center justify-between space-y-0">
        <CardTitle>{label}</CardTitle>
        <Icon className="size-4 text-muted-foreground" />
      </CardHeader>
      <CardContent>
        <div className={cn("text-2xl font-semibold tracking-tight", STATUS_TEXT[status])}>
          {value}
        </div>
        {subtext && <p className="mt-1 text-xs text-muted-foreground">{subtext}</p>}
      </CardContent>
    </Card>
  );
}
