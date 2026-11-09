"use client";

/** Every knowledge-vault document visible at the replay clock (GET /api/kb/documents). */

import { getKbDocuments } from "@/lib/api";
import { useAsync } from "@/hooks/use-async";
import type { ToolResult } from "@/lib/types";

export function useKbDocuments(asOf: string | null) {
  return useAsync<ToolResult>(() => (asOf ? getKbDocuments(asOf) : null), [asOf]);
}
