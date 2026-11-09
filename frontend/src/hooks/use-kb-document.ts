"use client";

/** One knowledge-vault document's visible sections (GET /api/kb/document/{doc_id}). */

import { getKbDocument } from "@/lib/api";
import { useAsync } from "@/hooks/use-async";
import type { ToolResult } from "@/lib/types";

export function useKbDocument(docId: string | null, asOf: string | null) {
  return useAsync<ToolResult>(
    () => (docId && asOf ? getKbDocument(docId, asOf) : null),
    [docId, asOf],
  );
}
