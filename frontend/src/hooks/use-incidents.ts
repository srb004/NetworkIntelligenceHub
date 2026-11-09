"use client";

/** Candidate incidents table data (GET /api/incidents). */

import { getIncidents } from "@/lib/api";
import { useAsync } from "@/hooks/use-async";
import type { IncidentsResponse } from "@/lib/types";

export function useIncidents(asOf: string | null) {
  return useAsync<IncidentsResponse>(() => (asOf ? getIncidents(asOf) : null), [asOf]);
}
