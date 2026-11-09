"use client";

/** Overview page data: KPI cards, trend series, site map points (GET /api/overview). */

import { getOverview } from "@/lib/api";
import { useAsync } from "@/hooks/use-async";
import type { OverviewResponse } from "@/lib/types";

export function useOverview(asOf: string | null) {
  return useAsync<OverviewResponse>(() => (asOf ? getOverview(asOf) : null), [asOf]);
}
