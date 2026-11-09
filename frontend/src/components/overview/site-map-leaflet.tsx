"use client";

/**
 * Live site map: imperative Leaflet over OpenStreetMap tiles, coloured by health.
 *
 * Loaded only via `next/dynamic(..., { ssr: false })` from site-map.tsx -- leaflet
 * touches `window`/`document` at import time and cannot run during server-side
 * rendering.
 *
 * Uses the Leaflet JS API directly (`L.map(...)`) instead of react-leaflet's
 * `<MapContainer>`. react-leaflet hands Leaflet a DOM node through React's own
 * render/commit cycle, which breaks under Next.js 16's `cacheComponents`/Activity
 * (a hidden-but-not-unmounted route) and React StrictMode's dev-only double
 * mount: Leaflet stamps the div with `_leaflet_id` on first init, and a second
 * render handing it the *same* node throws "Map container is being reused by
 * another instance". Creating the map imperatively in one `useEffect`, guarded
 * so it only ever runs once per real mount, and calling `map.remove()` in the
 * matching cleanup, means the DOM node is never handed to two Leaflet instances
 * and teardown is explicit rather than implied by React reconciling a
 * disappearing component.
 */

import "leaflet/dist/leaflet.css";

import L from "leaflet";
import { useEffect, useRef } from "react";

import type { SitePoint } from "@/lib/types";

const HEALTH_COLOR: Record<SitePoint["health"], string> = {
  healthy: "#10b981",
  degraded: "#f59e0b",
  critical: "#ef4444",
};

function mapCenter(sites: SitePoint[]): [number, number] {
  const located = sites.filter(
    (s): s is SitePoint & { latitude: number; longitude: number } =>
      s.latitude !== null && s.longitude !== null,
  );
  if (located.length === 0) return [39.1, -84.5];
  return [
    located.reduce((sum, s) => sum + s.latitude, 0) / located.length,
    located.reduce((sum, s) => sum + s.longitude, 0) / located.length,
  ];
}

export default function SiteMapLeaflet({ sites }: { sites: SitePoint[] }) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<L.Map | null>(null);
  const markersRef = useRef<L.CircleMarker[]>([]);

  useEffect(() => {
    // Guard against StrictMode's dev-only double invoke -- without this, the
    // second invocation would call L.map() on a div Leaflet already stamped.
    if (mapRef.current || !containerRef.current) return;

    const map = L.map(containerRef.current).setView(mapCenter(sites), 11);
    L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
    }).addTo(map);
    mapRef.current = map;

    return () => {
      map.remove();
      mapRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- map created once per real mount; `sites` syncs via the effect below
  }, []);

  useEffect(() => {
    const map = mapRef.current;
    if (!map) return;

    for (const marker of markersRef.current) marker.remove();
    markersRef.current = sites
      .filter((s): s is SitePoint & { latitude: number; longitude: number } =>
        s.latitude !== null && s.longitude !== null,
      )
      .map((site) =>
        L.circleMarker([site.latitude, site.longitude], {
          radius: 7,
          color: "white",
          weight: 1,
          fillColor: HEALTH_COLOR[site.health],
          fillOpacity: 0.9,
        })
          .bindPopup(
            `<div style="font-size:12px">
              <p style="font-weight:600;margin:0 0 2px"><span>${site.site_id}</span></p>
              <p style="margin:0">Ring: ${site.ring_id ?? "—"}</p>
              <p style="margin:0">Health: ${site.health}</p>
              <p style="margin:0">Drop: ${site.drop_pct?.toFixed(2) ?? "—"}%</p>
              <p style="margin:0">Loss: ${site.loss_pct?.toFixed(2) ?? "—"}%</p>
            </div>`,
          )
          .addTo(map),
      );
  }, [sites]);

  return <div ref={containerRef} className="h-full w-full rounded-lg" />;
}
