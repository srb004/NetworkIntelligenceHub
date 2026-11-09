"use client";

/**
 * Site map panel: live OpenStreetMap tiles when online, a plain SVG scatter
 * fallback otherwise (per docs/04_demo_storyline.md's offline-safe demo rule).
 * The tile view (site-map-leaflet.tsx) is imperative Leaflet, not react-leaflet --
 * see that module's docstring for why.
 */

import dynamic from "next/dynamic";
import { Component, type ReactNode, useEffect, useState } from "react";

import { SiteMapFallback } from "@/components/overview/site-map-fallback";
import type { SitePoint } from "@/lib/types";

const SiteMapLeaflet = dynamic(() => import("@/components/overview/site-map-leaflet"), {
  ssr: false,
  loading: () => (
    <div className="flex h-full items-center justify-center text-sm text-muted-foreground">
      Loading map…
    </div>
  ),
});

/**
 * Leaflet can throw while its DOM container is torn down and re-shown (e.g. when
 * Next.js keeps the page alive in the background while you switch tabs). Instead
 * of crashing the whole page, fall back to the SVG map; it still shows every site.
 */
class MapErrorBoundary extends Component<
  { fallback: ReactNode; children: ReactNode },
  { failed: boolean }
> {
  state = { failed: false };

  static getDerivedStateFromError(): { failed: boolean } {
    return { failed: true };
  }

  render(): ReactNode {
    return this.state.failed ? this.props.fallback : this.props.children;
  }
}

export function SiteMap({ sites }: { sites: SitePoint[] }) {
  const [isOnline, setIsOnline] = useState(true);

  useEffect(() => {
    // `navigator.onLine` doesn't exist during SSR -- this one-time sync from
    // the browser can only happen after mount.
    // eslint-disable-next-line react-hooks/set-state-in-effect
    setIsOnline(navigator.onLine);
    const goOnline = () => setIsOnline(true);
    const goOffline = () => setIsOnline(false);
    window.addEventListener("online", goOnline);
    window.addEventListener("offline", goOffline);
    return () => {
      window.removeEventListener("online", goOnline);
      window.removeEventListener("offline", goOffline);
    };
  }, []);

  const fallback = <SiteMapFallback sites={sites} />;
  if (!isOnline) return fallback;
  return (
    <MapErrorBoundary fallback={fallback}>
      <SiteMapLeaflet sites={sites} />
    </MapErrorBoundary>
  );
}
