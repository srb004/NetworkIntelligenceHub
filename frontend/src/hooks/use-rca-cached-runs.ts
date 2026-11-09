"use client";

/** Saved RCA run names for the "play a saved run" dropdown (GET /api/rca/cached). */

import { useState } from "react";

import { useAsync } from "@/hooks/use-async";
import { getCachedRcaRuns } from "@/lib/api";

export function useCachedRcaRuns() {
  const [refreshKey, setRefreshKey] = useState(0);
  const { data, isLoading } = useAsync(() => getCachedRcaRuns(), [refreshKey]);
  const refresh = () => setRefreshKey((key) => key + 1);
  return { names: data?.names ?? [], isLoading, refresh };
}
