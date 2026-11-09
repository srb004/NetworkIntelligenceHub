"use client";

/** Topbar badge: shown only when the backend or its LLM is unreachable. */

import { Badge } from "@/components/ui/badge";
import { useHealthStatus } from "@/hooks/use-health-status";

export function OfflineBadge() {
  const { showOfflineBadge } = useHealthStatus();
  if (!showOfflineBadge) return null;

  return <Badge variant="warning">Offline – replay mode</Badge>;
}
