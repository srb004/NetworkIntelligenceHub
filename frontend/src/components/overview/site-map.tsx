"use client";

/**
 * Site map panel: live OpenStreetMap tiles when online, a plain SVG scatter
 * fallback otherwise (per docs/04_demo_storyline.md's offline-safe demo rule).
 */

import dynamic from "next/dynamic";
import { useEffect, useState } from "react";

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

  return isOnline ? <SiteMapLeaflet sites={sites} /> : <SiteMapFallback sites={sites} />;
}
