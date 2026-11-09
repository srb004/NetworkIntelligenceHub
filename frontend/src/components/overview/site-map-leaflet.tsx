"use client";

/**
 * Live site map: react-leaflet over OpenStreetMap tiles, coloured by health.
 *
 * Loaded only via `next/dynamic(..., { ssr: false })` from site-map.tsx --
 * leaflet touches `window`/`document` at import time and cannot run during
 * server-side rendering.
 *
 * Two more guards on top of `ssr: false`, both needed to survive React 18
 * StrictMode's dev-only double mount (and fast refresh) without Leaflet's
 * "Map container is being reused by another instance": a `mounted` gate so
 * `MapContainer` never renders before the first real commit, and a fresh
 * `useId()`-derived `key` per mount so a remounted instance gets a brand
 * new DOM node instead of one Leaflet already stamped (`_leaflet_id`) --
 * reusing that node is exactly what throws.
 */

import "leaflet/dist/leaflet.css";

import { useEffect, useId, useState } from "react";
import { CircleMarker, MapContainer, Popup, TileLayer } from "react-leaflet";

import type { SitePoint } from "@/lib/types";

const HEALTH_COLOR: Record<SitePoint["health"], string> = {
  healthy: "#10b981",
  degraded: "#f59e0b",
  critical: "#ef4444",
};

export default function SiteMapLeaflet({ sites }: { sites: SitePoint[] }) {
  const mapKey = useId();
  const [mounted, setMounted] = useState(false);
  useEffect(() => {
    // One-time "we're past the first client commit" gate -- see module docstring.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setMounted(true);
  }, []);

  const located = sites.filter(
    (s): s is SitePoint & { latitude: number; longitude: number } =>
      s.latitude !== null && s.longitude !== null,
  );
  const center: [number, number] =
    located.length > 0
      ? [
          located.reduce((sum, s) => sum + s.latitude, 0) / located.length,
          located.reduce((sum, s) => sum + s.longitude, 0) / located.length,
        ]
      : [39.1, -84.5];

  if (!mounted) {
    return (
      <div className="flex h-full items-center justify-center text-sm text-muted-foreground">
        Loading map…
      </div>
    );
  }

  return (
    <MapContainer key={mapKey} center={center} zoom={11} className="h-full w-full rounded-lg">
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      {located.map((site) => (
        <CircleMarker
          key={site.site_id}
          center={[site.latitude, site.longitude]}
          radius={7}
          pathOptions={{
            color: "white",
            weight: 1,
            fillColor: HEALTH_COLOR[site.health],
            fillOpacity: 0.9,
          }}
        >
          <Popup>
            <div className="text-xs">
              <p className="font-semibold">{site.site_id}</p>
              <p>Ring: {site.ring_id ?? "—"}</p>
              <p>Health: {site.health}</p>
              <p>Drop: {site.drop_pct?.toFixed(2) ?? "—"}%</p>
              <p>Loss: {site.loss_pct?.toFixed(2) ?? "—"}%</p>
            </div>
          </Popup>
        </CircleMarker>
      ))}
    </MapContainer>
  );
}
