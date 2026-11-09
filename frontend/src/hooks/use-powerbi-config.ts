"use client";

/** BI Dashboards page config: the secure-embed URL, if any (GET /api/powerbi/config). */

import { getPowerBIConfig } from "@/lib/api";
import { useAsync } from "@/hooks/use-async";
import type { PowerBIConfigResponse } from "@/lib/types";

export function usePowerBIConfig() {
  return useAsync<PowerBIConfigResponse>(() => getPowerBIConfig(), []);
}
