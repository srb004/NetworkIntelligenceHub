"use client";

/**
 * The portal-wide replay clock: current `as_of` plus the configured demo moments.
 *
 * Where this sits in the flow:
 *   GET /api/clock -> [this provider] -> every page via `useReplayClock()`
 *   (Overview's KPIs/trend/map, Root Cause AI's default `as_of`, etc.).
 *
 * What it does:
 *   Fetches the default `as_of` + demo-moment presets once on mount, holds
 *   the currently-selected `as_of` in state, and exposes it (plus a setter
 *   and the preset list) to the whole app via context.
 */

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

import { getClock } from "@/lib/api";
import type { DemoMoment } from "@/lib/types";

interface ReplayClockContextValue {
  asOf: string | null;
  setAsOf: (asOf: string) => void;
  demoMoments: DemoMoment[];
  isLoading: boolean;
}

const ReplayClockContext = createContext<ReplayClockContextValue | null>(null);

export function ReplayClockProvider({ children }: { children: ReactNode }) {
  const [asOf, setAsOf] = useState<string | null>(null);
  const [demoMoments, setDemoMoments] = useState<DemoMoment[]>([]);
  const [isLoading, setIsLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    getClock()
      .then((clock) => {
        if (cancelled) return;
        setAsOf(clock.default_as_of);
        setDemoMoments(clock.demo_moments);
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <ReplayClockContext.Provider value={{ asOf, setAsOf, demoMoments, isLoading }}>
      {children}
    </ReplayClockContext.Provider>
  );
}

export function useReplayClock(): ReplayClockContextValue {
  const ctx = useContext(ReplayClockContext);
  if (!ctx) throw new Error("useReplayClock must be used within ReplayClockProvider");
  return ctx;
}
