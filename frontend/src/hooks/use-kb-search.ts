"use client";

/** Knowledge Base search results (GET /api/kb/search). */

import { getKbSearch } from "@/lib/api";
import { useAsync } from "@/hooks/use-async";
import type { ToolResult } from "@/lib/types";

export function useKbSearch(query: string, asOf: string | null) {
  return useAsync<ToolResult>(
    () => (asOf && query.trim() ? getKbSearch(query, asOf) : null),
    [query, asOf],
  );
}
