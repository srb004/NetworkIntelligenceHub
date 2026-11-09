"use client";

/**
 * Polls GET /health so the topbar can show an honest "Offline" badge when
 * the backend or its configured LLM isn't reachable -- saved-run replay and
 * BM25 knowledge-base search both work fine in that state (no LLM call),
 * this is purely a heads-up for the presenter.
 */

import { useEffect, useState } from "react";

import { getHealth } from "@/lib/api";
import type { HealthResponse } from "@/lib/types";

const POLL_INTERVAL_MS = 30_000;

export interface UseHealthStatusResult {
  health: HealthResponse | null;
  showOfflineBadge: boolean;
}

export function useHealthStatus(): UseHealthStatusResult {
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [isUnreachable, setIsUnreachable] = useState(false);

  useEffect(() => {
    let cancelled = false;

    const poll = async () => {
      try {
        const result = await getHealth();
        if (!cancelled) {
          setHealth(result);
          setIsUnreachable(false);
        }
      } catch {
        if (!cancelled) {
          setHealth(null);
          setIsUnreachable(true);
        }
      }
    };

    void poll();
    const interval = setInterval(() => void poll(), POLL_INTERVAL_MS);
    return () => {
      cancelled = true;
      clearInterval(interval);
    };
  }, []);

  return { health, showOfflineBadge: isUnreachable || health?.llm_reachable === false };
}
