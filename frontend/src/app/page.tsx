"use client";

/**
 * Overview page: KPI cards, 24h drop%/loss% trend, site map, incidents table.
 *
 * Data source: GET /api/overview + GET /api/incidents (src/hooks/use-overview.ts,
 * src/hooks/use-incidents.ts), both driven by the shared replay clock
 * (src/lib/replay-clock-provider.tsx).
 */

import { AlertTriangle, Gauge, Radio, Siren } from "lucide-react";

import { IncidentsTable } from "@/components/overview/incidents-table";
import { KpiCard, type KpiStatus } from "@/components/overview/kpi-card";
import { SiteMap } from "@/components/overview/site-map";
import { TrendChart } from "@/components/overview/trend-chart";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { useIncidents } from "@/hooks/use-incidents";
import { useOverview } from "@/hooks/use-overview";
import { useReplayClock } from "@/lib/replay-clock-provider";

function pct(value: number | null): string {
  return value === null ? "—" : `${value.toFixed(2)}%`;
}

export default function OverviewPage() {
  const { asOf } = useReplayClock();
  const overview = useOverview(asOf);
  const incidents = useIncidents(asOf);

  const kpis = overview.data?.kpis;
  const degradedStatus: KpiStatus =
    kpis && kpis.total_sites > 0
      ? kpis.degraded_sites / kpis.total_sites > 0.3
        ? "critical"
        : kpis.degraded_sites > 0
          ? "degraded"
          : "healthy"
      : "neutral";
  const incidentStatus: KpiStatus = kpis
    ? kpis.open_incidents > 0
      ? "critical"
      : "healthy"
    : "neutral";

  return (
    <div className="flex flex-col gap-4">
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <KpiCard
          icon={Siren}
          label="Open Incidents"
          value={kpis ? String(kpis.open_incidents) : "—"}
          subtext={kpis ? `${kpis.root_cause_groups} root-cause group(s)` : undefined}
          status={incidentStatus}
        />
        <KpiCard
          icon={Radio}
          label="Degraded Sites"
          value={kpis ? `${kpis.degraded_sites} / ${kpis.total_sites}` : "—"}
          status={degradedStatus}
        />
        <KpiCard
          icon={AlertTriangle}
          label="Active Alarms"
          value={kpis ? String(kpis.active_alarms) : "—"}
          subtext={kpis ? `→ ${kpis.root_cause_groups} root-cause group(s)` : undefined}
          status={kpis && kpis.active_alarms > 0 ? "degraded" : "healthy"}
        />
        <KpiCard
          icon={Gauge}
          label="Avg Drop % / Loss %"
          value={kpis ? `${pct(kpis.avg_drop_pct)} / ${pct(kpis.avg_loss_pct)}` : "—"}
          status={degradedStatus}
        />
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader>
            <CardTitle>24h Drop % / Transport Loss %</CardTitle>
          </CardHeader>
          <CardContent>
            {overview.data ? (
              <TrendChart trend={overview.data.trend} />
            ) : (
              <div className="h-[280px] animate-pulse rounded-lg bg-muted" />
            )}
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Site Health Map</CardTitle>
          </CardHeader>
          <CardContent className="h-[280px]">
            {overview.data ? (
              <SiteMap sites={overview.data.sites} />
            ) : (
              <div className="h-full animate-pulse rounded-lg bg-muted" />
            )}
          </CardContent>
        </Card>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Candidate Incidents</CardTitle>
        </CardHeader>
        <CardContent>
          {incidents.data ? (
            <IncidentsTable incidents={incidents.data.incidents} />
          ) : (
            <div className="h-24 animate-pulse rounded-lg bg-muted" />
          )}
        </CardContent>
      </Card>
    </div>
  );
}
