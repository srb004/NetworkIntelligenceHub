"use client";

/**
 * Root Cause AI (the hero page): question box, live agent timeline, final report.
 *
 * Data source: POST /api/rca/stream (live) / GET /api/rca/cached/{name} (replay),
 * both via src/hooks/use-rca-stream.ts (SSE). `incident_id`/`question` query
 * params pre-fill the form when opened from the Overview page's "Investigate".
 */

import { Loader2, Play, Sparkles } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";

import { AgentTimeline } from "@/components/rca/agent-timeline";
import { ReportPanel } from "@/components/rca/report-panel";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useRcaStream } from "@/hooks/use-rca-stream";
import { useReplayClock } from "@/lib/replay-clock-provider";

function RootCauseAiContent() {
  const { asOf } = useReplayClock();
  const searchParams = useSearchParams();
  const [question, setQuestion] = useState(
    searchParams.get("question") ?? "What is the root cause and what should we do?",
  );
  const [savedRunName, setSavedRunName] = useState("hero");
  const incidentId = searchParams.get("incident_id") ?? undefined;
  const { trace, report, evidence, isRunning, error, runInvestigation, playCachedRun } =
    useRcaStream();

  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-[320px_1fr_1fr]">
      <Card className="h-fit">
        <CardHeader>
          <CardTitle>Investigate</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-3">
          <Textarea
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="What is the root cause of the Riverside degradation?"
            rows={4}
          />
          <p className="text-xs text-muted-foreground">
            Replay clock: {asOf ? asOf.replace("T", " ") : "loading…"}
            {incidentId && (
              <>
                <br />
                Incident: <span className="font-mono">{incidentId}</span>
              </>
            )}
          </p>
          <Button
            disabled={!asOf || isRunning}
            onClick={() => asOf && runInvestigation(question, asOf, incidentId)}
          >
            {isRunning ? <Loader2 className="size-4 animate-spin" /> : <Sparkles className="size-4" />}
            Run investigation
          </Button>

          <div className="mt-2 flex flex-col gap-2 border-t border-border pt-3">
            <p className="text-xs font-medium text-muted-foreground">Play a saved run</p>
            <div className="flex gap-2">
              <Input
                value={savedRunName}
                onChange={(e) => setSavedRunName(e.target.value)}
                placeholder="hero"
              />
              <Button
                variant="outline"
                disabled={isRunning}
                onClick={() => playCachedRun(savedRunName)}
              >
                <Play className="size-4" />
              </Button>
            </div>
          </div>

          {error && <p className="text-xs text-red-500">{error}</p>}
        </CardContent>
      </Card>

      <Card className="h-fit">
        <CardHeader>
          <CardTitle>Agent trace</CardTitle>
        </CardHeader>
        <CardContent className="max-h-[75vh] overflow-y-auto">
          <AgentTimeline trace={trace} isRunning={isRunning} />
        </CardContent>
      </Card>

      <div className="max-h-[80vh] overflow-y-auto">
        {report ? (
          <ReportPanel report={report} evidence={evidence} />
        ) : (
          <Card>
            <CardContent className="py-16 text-center text-sm text-muted-foreground">
              Run an investigation or play a saved run to see the report.
            </CardContent>
          </Card>
        )}
      </div>
    </div>
  );
}

export default function RootCauseAiPage() {
  return (
    <Suspense fallback={<div className="h-[70vh] animate-pulse rounded-lg bg-muted" />}>
      <RootCauseAiContent />
    </Suspense>
  );
}
