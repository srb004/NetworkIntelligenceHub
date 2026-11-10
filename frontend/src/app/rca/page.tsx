"use client";

/**
 * Root Cause AI (the primary investigation page): a slim collapsible left
 * rail (Investigate + live agent trace) and the final report taking the
 * remaining width.
 *
 * Data source: POST /api/rca/stream (live) / GET /api/rca/cached/{name} (replay),
 * both via src/hooks/use-rca-stream.ts (SSE). `incident_id`/`question`/
 * `incident_label` query params pre-fill the form when opened from the
 * Overview page's "Investigate" button.
 */

import {
  Activity,
  Check,
  ChevronLeft,
  ChevronRight,
  Loader2,
  Play,
  Save,
  Sparkles,
} from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { AgentTimeline } from "@/components/rca/agent-timeline";
import { CollapsibleSection } from "@/components/rca/collapsible-section";
import { ReportPanel } from "@/components/rca/report-panel";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useCachedRcaRuns } from "@/hooks/use-rca-cached-runs";
import { useRcaStream } from "@/hooks/use-rca-stream";
import { saveRcaRun } from "@/lib/api";
import { friendlyRunName } from "@/lib/demo-runs";
import { useReplayClock } from "@/lib/replay-clock-provider";
import { cn } from "@/lib/utils";

function RootCauseAiContent() {
  const { asOf, demoMoments } = useReplayClock();
  const searchParams = useSearchParams();
  const selectedMoment = demoMoments.find((m) => m.as_of === asOf);
  const [question, setQuestion] = useState(
    searchParams.get("question") ??
      selectedMoment?.question ??
      "What is the root cause and what should we do?",
  );
  const incidentId = searchParams.get("incident_id") ?? undefined;
  const incidentLabel = searchParams.get("incident_label") ?? undefined;
  const { trace, report, evidence, isRunning, error, runInvestigation, playCachedRun } =
    useRcaStream();
  const { names: savedRunNames, isLoading: isLoadingSavedRuns, refresh: refreshSavedRuns } =
    useCachedRcaRuns();
  const [selectedRunName, setSelectedRunName] = useState("");
  const [saveName, setSaveName] = useState(selectedMoment?.key ?? "investigation");
  const [saveState, setSaveState] = useState<"idle" | "saving" | "saved" | "error">("idle");

  const [railCollapsed, setRailCollapsed] = useState(false);
  const [investigateOpen, setInvestigateOpen] = useState(true);
  const [traceOpen, setTraceOpen] = useState(true);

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

  const expandTo = (section: "investigate" | "trace") => {
    setRailCollapsed(false);
    setInvestigateOpen(section === "investigate" ? true : investigateOpen);
    setTraceOpen(section === "trace" ? true : traceOpen);
  };

  return (
    <div className="flex flex-col gap-4 xl:flex-row xl:items-start">
      <div
        className={cn(
          "flex shrink-0 flex-col gap-2 transition-[width] duration-200",
          railCollapsed ? "xl:w-12" : "xl:w-80",
        )}
      >
        <button
          type="button"
          aria-label={railCollapsed ? "Expand investigate panel" : "Collapse investigate panel"}
          onClick={() => setRailCollapsed((c) => !c)}
          className="hidden h-7 w-7 items-center justify-center self-end rounded-md text-muted-foreground hover:bg-muted hover:text-foreground xl:flex"
        >
          {railCollapsed ? <ChevronRight className="size-4" /> : <ChevronLeft className="size-4" />}
        </button>

        {railCollapsed ? (
          <div className="hidden flex-col gap-2 xl:flex">
            <button
              type="button"
              aria-label="Open Investigate"
              onClick={() => expandTo("investigate")}
              className="flex size-9 items-center justify-center rounded-lg border border-border bg-card text-muted-foreground hover:text-foreground"
            >
              <Sparkles className="size-4" />
            </button>
            <button
              type="button"
              aria-label="Open agent trace"
              onClick={() => expandTo("trace")}
              className="flex size-9 items-center justify-center rounded-lg border border-border bg-card text-muted-foreground hover:text-foreground"
            >
              <Activity className="size-4" />
            </button>
          </div>
        ) : (
          <>
            <CollapsibleSection title="Investigate" open={investigateOpen} onToggle={() => setInvestigateOpen((o) => !o)}>
              <Textarea
                value={question}
                onChange={(e) => setQuestion(e.target.value)}
                placeholder="What is the root cause of the Riverside degradation?"
                rows={4}
              />
              <p className="text-xs text-muted-foreground">
                Replay clock: {asOf ? asOf.replace("T", " ") : "loading…"}
                {incidentLabel && (
                  <>
                    <br />
                    Incident: {incidentLabel}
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
                <div className="flex min-w-0 gap-2">
                  <select
                    value={selectedRunName}
                    onChange={(e) => setSelectedRunName(e.target.value)}
                    disabled={isLoadingSavedRuns || savedRunNames.length === 0}
                    className="h-9 w-full min-w-0 flex-1 truncate rounded-md border border-input bg-transparent px-2 text-sm disabled:opacity-50"
                  >
                    {savedRunNames.length === 0 ? (
                      <option value="">No saved runs yet</option>
                    ) : (
                      savedRunNames.map((name) => (
                        <option key={name} value={name}>
                          {friendlyRunName(name)}
                        </option>
                      ))
                    )}
                  </select>
                  <Button
                    variant="outline"
                    className="shrink-0"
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
                      placeholder="demo-run-name"
                    />
                    <Button variant="outline" onClick={saveAsDemoRun} disabled={saveState === "saving"}>
                      {saveState === "saved" ? <Check className="size-4" /> : <Save className="size-4" />}
                    </Button>
                  </div>
                  {saveState === "error" && (
                    <p className="text-xs text-destructive">Could not save this run.</p>
                  )}
                </div>
              )}

              {error && <p className="text-xs text-destructive">{error}</p>}
            </CollapsibleSection>

            {report && (
            <CollapsibleSection title="Agent trace" open={traceOpen} onToggle={() => setTraceOpen((o) => !o)}>
              <div className="max-h-[60vh] overflow-y-auto">
                <AgentTimeline trace={trace} isRunning={isRunning} />
              </div>
            </CollapsibleSection>
            )}
          </>
        )}
      </div>

      <div className="min-w-0 flex-1">
        {report ? (
          <ReportPanel report={report} evidence={evidence} trace={trace} />
        ) : isRunning || trace.length > 0 ? (
          <Card>
            <CardContent className="flex flex-col gap-3 py-5">
              <div className="flex items-center gap-2 text-sm font-semibold">
                {isRunning && <Loader2 className="size-4 animate-spin text-primary" />}
                Agents at work: live investigation trace
              </div>
              <AgentTimeline trace={trace} isRunning={isRunning} />
            </CardContent>
          </Card>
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
