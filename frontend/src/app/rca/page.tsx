"use client";

/**
 * Root Cause AI (the hero page): question box, live agent timeline, final report.
 *
 * Data source: POST /api/rca/stream (live) / GET /api/rca/cached/{name} (replay),
 * both via src/hooks/use-rca-stream.ts (SSE). `incident_id`/`question` query
 * params pre-fill the form when opened from the Overview page's "Investigate".
 */

import { Check, Loader2, Play, Save, Sparkles } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { AgentTimeline } from "@/components/rca/agent-timeline";
import { ReportPanel } from "@/components/rca/report-panel";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useCachedRcaRuns } from "@/hooks/use-rca-cached-runs";
import { useRcaStream } from "@/hooks/use-rca-stream";
import { saveRcaRun } from "@/lib/api";
import { useReplayClock } from "@/lib/replay-clock-provider";

function RootCauseAiContent() {
  const { asOf } = useReplayClock();
  const searchParams = useSearchParams();
  const [question, setQuestion] = useState(
    searchParams.get("question") ?? "What is the root cause and what should we do?",
  );
  const incidentId = searchParams.get("incident_id") ?? undefined;
  const { trace, report, evidence, isRunning, error, runInvestigation, playCachedRun } =
    useRcaStream();
  const { names: savedRunNames, isLoading: isLoadingSavedRuns, refresh: refreshSavedRuns } =
    useCachedRcaRuns();
  const [selectedRunName, setSelectedRunName] = useState("");
  const [saveName, setSaveName] = useState("hero");
  const [saveState, setSaveState] = useState<"idle" | "saving" | "saved" | "error">("idle");

  useEffect(() => {
    // Default the dropdown to the first saved run once the list loads.
    if (!selectedRunName && savedRunNames.length > 0) {
      // eslint-disable-next-line react-hooks/set-state-in-effect -- syncing to an external list fetch
      setSelectedRunName(savedRunNames[0]);
    }
  }, [savedRunNames, selectedRunName]);

  const saveAsDemoRun = async () => {
    setSaveState("saving");
    try {
      await saveRcaRun(saveName);
      setSaveState("saved");
      refreshSavedRuns();
    } catch {
      setSaveState("error");
    }
  };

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
              <select
                value={selectedRunName}
                onChange={(e) => setSelectedRunName(e.target.value)}
                disabled={isLoadingSavedRuns || savedRunNames.length === 0}
                className="h-9 flex-1 rounded-md border border-input bg-transparent px-2 text-sm disabled:opacity-50"
              >
                {savedRunNames.length === 0 ? (
                  <option value="">No saved runs yet</option>
                ) : (
                  savedRunNames.map((name) => (
                    <option key={name} value={name}>
                      {name}
                    </option>
                  ))
                )}
              </select>
              <Button
                variant="outline"
                disabled={isRunning || savedRunNames.length === 0}
                onClick={() => selectedRunName && playCachedRun(selectedRunName)}
              >
                <Play className="size-4" />
              </Button>
            </div>
            {savedRunNames.length === 0 && (
              <p className="text-xs text-muted-foreground">
                Run an investigation, then Save as demo run.
              </p>
            )}
          </div>

          {report && (
            <div className="flex flex-col gap-2 border-t border-border pt-3">
              <p className="text-xs font-medium text-muted-foreground">Save as demo run</p>
              <div className="flex gap-2">
                <Input
                  value={saveName}
                  onChange={(e) => {
                    setSaveName(e.target.value);
                    setSaveState("idle");
                  }}
                  placeholder="hero"
                />
                <Button variant="outline" onClick={saveAsDemoRun} disabled={saveState === "saving"}>
                  {saveState === "saved" ? (
                    <Check className="size-4" />
                  ) : (
                    <Save className="size-4" />
                  )}
                </Button>
              </div>
              {saveState === "error" && (
                <p className="text-xs text-red-500">Could not save this run.</p>
              )}
            </div>
          )}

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
