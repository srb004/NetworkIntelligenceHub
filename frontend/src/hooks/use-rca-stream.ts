"use client";

/**
 * Root Cause AI's live agent trace: drives both a real run and a cached replay.
 *
 * Where this sits in the flow:
 *   nih.api.routers.rca (SSE: `event: trace`*, then `event: report`) ->
 *   [this hook] -> the Root Cause AI page's timeline + report panel.
 */

import { useCallback, useRef, useState } from "react";

import { apiBaseUrl } from "@/lib/api";
import { streamSse } from "@/lib/sse";
import type { Evidence, RCAReport, TraceEvent } from "@/lib/types";

export interface UseRcaStreamResult {
  trace: TraceEvent[];
  report: RCAReport | null;
  evidence: Record<string, Evidence>;
  isRunning: boolean;
  error: string | null;
  runInvestigation: (question: string, asOf: string, incidentId?: string) => Promise<void>;
  playCachedRun: (name: string) => Promise<void>;
  reset: () => void;
}

export function useRcaStream(): UseRcaStreamResult {
  const [trace, setTrace] = useState<TraceEvent[]>([]);
  const [report, setReport] = useState<RCAReport | null>(null);
  const [evidence, setEvidence] = useState<Record<string, Evidence>>({});
  const [isRunning, setIsRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const runIdRef = useRef(0);

  const consume = useCallback(async (input: RequestInfo | URL, init?: RequestInit) => {
    const runId = ++runIdRef.current;
    setTrace([]);
    setReport(null);
    setEvidence({});
    setError(null);
    setIsRunning(true);
    try {
      for await (const message of streamSse(input, init)) {
        if (runId !== runIdRef.current) return; // a newer run superseded this one
        if (message.event === "trace") {
          setTrace((prev) => [...prev, JSON.parse(message.data) as TraceEvent]);
        } else if (message.event === "report") {
          const parsed = JSON.parse(message.data) as {
            report: RCAReport | null;
            evidence: Record<string, Evidence>;
          };
          setReport(parsed.report);
          setEvidence(parsed.evidence);
        } else if (message.event === "error") {
          const parsed = JSON.parse(message.data) as { message: string };
          setError(parsed.message);
        }
      }
    } catch (err) {
      if (runId === runIdRef.current) setError((err as Error).message);
    } finally {
      if (runId === runIdRef.current) setIsRunning(false);
    }
  }, []);

  const runInvestigation = useCallback(
    (question: string, asOf: string, incidentId?: string) =>
      consume(`${apiBaseUrl()}/api/rca/stream`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question, as_of: asOf, incident_id: incidentId ?? null }),
      }),
    [consume],
  );

  const playCachedRun = useCallback(
    (name: string) => consume(`${apiBaseUrl()}/api/rca/cached/${encodeURIComponent(name)}`),
    [consume],
  );

  const reset = useCallback(() => {
    runIdRef.current += 1;
    setTrace([]);
    setReport(null);
    setEvidence({});
    setError(null);
    setIsRunning(false);
  }, []);

  return { trace, report, evidence, isRunning, error, runInvestigation, playCachedRun, reset };
}
