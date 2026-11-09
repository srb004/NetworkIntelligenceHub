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
  const history = overview.data?.history;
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
          numericValue={kpis?.open_incidents}
          previousValue={history?.yesterday_open_incidents}
          sparkline={history?.open_incidents_sparkline}
        />
        <KpiCard
          icon={Radio}
          label="Degraded Sites"
          value={kpis ? `${kpis.degraded_sites} / ${kpis.total_sites}` : "—"}
          status={degradedStatus}
          numericValue={kpis?.degraded_sites}
          previousValue={history?.yesterday_degraded_sites}
          sparkline={history?.degraded_sites_sparkline}
        />
        <KpiCard
          icon={AlertTriangle}
          label="Active Alarms"
          value={kpis ? String(kpis.active_alarms) : "—"}
          subtext={kpis ? `→ ${kpis.root_cause_groups} root-cause group(s)` : undefined}
          status={kpis && kpis.active_alarms > 0 ? "degraded" : "healthy"}
          numericValue={kpis?.active_alarms}
          previousValue={history?.yesterday_active_alarms}
          sparkline={history?.active_alarms_sparkline}
        />
        <KpiCard
          icon={Gauge}
          label="Avg Drop % / Loss %"
          value={kpis ? `${pct(kpis.avg_drop_pct)} / ${pct(kpis.avg_loss_pct)}` : "—"}
          status={degradedStatus}
          numericValue={kpis?.avg_drop_pct ?? undefined}
          previousValue={history?.yesterday_avg_drop_pct}
          sparkline={history?.avg_drop_pct_sparkline}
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
          <p className="px-5 text-xs text-muted-foreground">
            Synthetic demo network — no real subscriber or location data.
          </p>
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
