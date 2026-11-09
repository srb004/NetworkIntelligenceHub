"use client";

/**
 * Ask the Network: a small tool-calling agent that answers free-text
 * network questions by reaching for any read-only KPI/transport/alarm/
 * change/topology/event/weather/power/ticket/care/detection/knowledge tool
 * (including the Q01-Q20 query-library templates), with up to 6 tool calls.
 *
 * Data source: POST /api/ask/stream (src/hooks/use-ask-stream.ts), an SSE
 * stream of live tool-call trace events ending in a final structured
 * answer, driven by the shared replay clock
 * (src/lib/replay-clock-provider.tsx). Conversation memory (last 6 turns)
 * is resent with each new question so follow-ups like "and for R4?" work.
 */

import { ChevronDown, ChevronUp, Loader2, SendHorizonal } from "lucide-react";
import { useState } from "react";

import { CollapsibleTable } from "@/components/ask/collapsible-table";
import { FollowUpChips } from "@/components/ask/follow-up-chips";
import { ToolCallChips } from "@/components/ask/tool-call-chips";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useAskStream, type AskTurn } from "@/hooks/use-ask-stream";
import { renderMinimalMarkdown } from "@/lib/minimal-markdown";
import { useReplayClock } from "@/lib/replay-clock-provider";

function TurnTraceToggle({ turn }: { turn: AskTurn }) {
  const [open, setOpen] = useState(false);
  if (turn.trace.length === 0) return null;

  const toolCallCount = turn.trace.filter((e) => e.kind === "tool_call").length;
  return (
    <div className="flex flex-col gap-1.5">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className="flex w-fit cursor-pointer items-center gap-1 text-xs text-muted-foreground hover:underline"
      >
        {open ? <ChevronUp className="size-3" /> : <ChevronDown className="size-3" />}
        {open ? "Hide reasoning" : `Show reasoning (${toolCallCount} tool call${toolCallCount === 1 ? "" : "s"})`}
      </button>
      {open && <ToolCallChips trace={turn.trace} />}
    </div>
  );
}

function AnswerCard({ turn, onPickFollowUp }: { turn: AskTurn; onPickFollowUp: (q: string) => void }) {
  const final = turn.final;
  if (!final) return null;

  return (
    <Card className="max-w-[85%] min-w-0">
      <CardContent className="flex min-w-0 flex-col gap-3 py-3">
        <div className="text-sm">{renderMinimalMarkdown(final.answer)}</div>

        {final.suggest_rca && (
          <p className="rounded-md border border-primary/30 bg-primary/5 px-2 py-1.5 text-xs text-foreground">
            {final.rca_suggestion_reason ?? "This looks like a full root-cause question."} Consider opening
            Root Cause AI for a complete investigation.
          </p>
        )}

        {final.tables.map((table) => (
          <CollapsibleTable key={table.evidence_id} table={table} />
        ))}

        {final.tools_used.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-xs text-muted-foreground">Tools used:</span>
            {final.tools_used.map((name) => (
              <Badge key={name} variant="outline">
                {name}
              </Badge>
            ))}
          </div>
        )}

        {final.warnings.length > 0 && (
          <p className="text-xs text-warning">{final.warnings.join(" ")}</p>
        )}

        <TurnTraceToggle turn={turn} />

        <FollowUpChips questions={final.follow_up_questions} onPick={onPickFollowUp} />
      </CardContent>
    </Card>
  );
}

export default function AskTheNetworkPage() {
  const { asOf } = useReplayClock();
  const { turns, ask, isThinking } = useAskStream();
  const [draft, setDraft] = useState("");

  const submit = (question?: string) => {
    const text = (question ?? draft).trim();
    if (!text || !asOf || isThinking) return;
    setDraft("");
    void ask(text, asOf);
  };

  return (
    <div className="flex h-[calc(100vh-7rem)] w-full min-w-0 flex-col gap-4">
      <div className="min-w-0 flex-1 overflow-y-auto">
        {turns.length === 0 && (
          <p className="py-16 text-center text-sm text-muted-foreground">
            Ask a question like &ldquo;Which other routers run 7.5.0?&rdquo;
          </p>
        )}
        <div className="flex min-w-0 flex-col gap-4">
          {turns.map((turn) => (
            <div key={turn.id} className="flex min-w-0 flex-col gap-2">
              <div className="max-w-[85%] self-end rounded-xl bg-primary px-3 py-2 text-sm break-words text-primary-foreground">
                {turn.question}
              </div>

              {turn.status === "thinking" && (
                <Card className="max-w-[85%] min-w-0">
                  <CardContent className="flex flex-col gap-2 py-3">
                    <p className="flex items-center gap-2 text-sm text-muted-foreground">
                      <Loader2 className="size-3.5 animate-spin" />
                      Thinking…
                    </p>
                    <ToolCallChips trace={turn.trace} />
                  </CardContent>
                </Card>
              )}

              {turn.status === "error" && (
                <Card className="max-w-[85%] min-w-0 border-destructive/30 bg-destructive/5">
                  <CardContent className="py-3 text-sm text-destructive">{turn.error}</CardContent>
                </Card>
              )}

              {turn.status === "done" && <AnswerCard turn={turn} onPickFollowUp={submit} />}
            </div>
          ))}
        </div>
      </div>

      <div className="flex w-full min-w-0 gap-2">
        <Input
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") submit();
          }}
          placeholder="Ask the network…"
          disabled={!asOf || isThinking}
        />
        <Button onClick={() => submit()} disabled={!asOf || isThinking}>
          {isThinking ? (
            <Loader2 className="size-4 animate-spin" />
          ) : (
            <SendHorizonal className="size-4" />
          )}
        </Button>
      </div>
    </div>
  );
}
