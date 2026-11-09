"use client";

/** Offline fallback for the site map: a plain lat/lon SVG scatter, no tile server needed. */

import type { SitePoint } from "@/lib/types";

const HEALTH_FILL: Record<SitePoint["health"], string> = {
  healthy: "#10b981",
  degraded: "#f59e0b",
  critical: "#ef4444",
};

export function SiteMapFallback({ sites }: { sites: SitePoint[] }) {
  const located = sites.filter(
    (s): s is SitePoint & { latitude: number; longitude: number } =>
      s.latitude !== null && s.longitude !== null,
  );
  if (located.length === 0) {
    return (
      <div className="flex h-full items-center justify-center text-sm text-muted-foreground">
        No located sites to plot.
      </div>
    );
  }

  const lats = located.map((s) => s.latitude);
  const lons = located.map((s) => s.longitude);
  const [minLat, maxLat] = [Math.min(...lats), Math.max(...lats)];
  const [minLon, maxLon] = [Math.min(...lons), Math.max(...lons)];
  const latSpan = maxLat - minLat || 1;
  const lonSpan = maxLon - minLon || 1;
  const pad = 10;

  const toXY = (lat: number, lon: number) => ({
    // Latitude increases northward but SVG y increases downward -- flip it.
    x: pad + ((lon - minLon) / lonSpan) * (100 - 2 * pad),
    y: pad + ((maxLat - lat) / latSpan) * (100 - 2 * pad),
  });

  return (
    <div className="flex h-full flex-col gap-2">
      <p className="text-xs text-muted-foreground">
        Offline mode: plain lat/lon scatter (no map tiles).
      </p>
      <svg viewBox="0 0 100 100" className="h-full w-full flex-1">
        {located.map((site) => {
          const { x, y } = toXY(site.latitude, site.longitude);
          return (
            <circle
              key={site.site_id}
              cx={x}
              cy={y}
              r={2}
              fill={HEALTH_FILL[site.health]}
              stroke="white"
              strokeWidth={0.3}
            >
              <title>
                {site.site_id} ({site.ring_id ?? "no ring"}) — {site.health}
              </title>
            </circle>
          );
        })}
      </svg>
    </div>
  );
}
