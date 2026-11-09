"use client";

/**
 * Ask the Network: chat-style natural-language queries over the approved
 * query-library templates (Q01-Q20).
 *
 * Data source: POST /api/ask (src/hooks/use-ask.ts), driven by the shared
 * replay clock (src/lib/replay-clock-provider.tsx).
 */

import { Loader2, SendHorizonal } from "lucide-react";
import { useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { useAsk } from "@/hooks/use-ask";
import { useReplayClock } from "@/lib/replay-clock-provider";

export default function AskTheNetworkPage() {
  const { asOf } = useReplayClock();
  const { turns, ask, isLoading } = useAsk(asOf);
  const [draft, setDraft] = useState("");

  const submit = () => {
    const question = draft.trim();
    if (!question) return;
    setDraft("");
    void ask(question);
  };

  return (
    <div className="mx-auto flex h-[calc(100vh-7rem)] max-w-3xl flex-col gap-4">
      <div className="flex-1 overflow-y-auto">
        {turns.length === 0 && (
          <p className="py-16 text-center text-sm text-muted-foreground">
            Ask a question like &ldquo;Which other routers run 7.5.0?&rdquo;
          </p>
        )}
        <div className="flex flex-col gap-4">
          {turns.map((turn, idx) => (
            <div key={idx} className="flex flex-col gap-2">
              <div className="self-end rounded-xl bg-primary px-3 py-2 text-sm text-primary-foreground">
                {turn.question}
              </div>
              {turn.error && (
                <Card className="border-red-500/30 bg-red-500/5">
                  <CardContent className="py-3 text-sm text-red-600 dark:text-red-400">
                    {turn.error}
                  </CardContent>
                </Card>
              )}
              {turn.answer && (
                <Card>
                  <CardContent className="flex flex-col gap-2 py-3">
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-sm">{turn.answer.summary}</p>
                      {turn.answer.query_id && (
                        <Badge variant="outline">{turn.answer.query_id}</Badge>
                      )}
                    </div>
                    {turn.answer.template_question && (
                      <p className="text-xs text-muted-foreground">
                        Template: {turn.answer.template_question}
                      </p>
                    )}
                    {turn.answer.rows.length > 0 && (
                      <div className="overflow-x-auto rounded-md border border-border">
                        <table className="w-full text-left text-xs">
                          <thead>
                            <tr className="border-b border-border bg-muted/50">
                              {turn.answer.columns.map((col) => (
                                <th key={col} className="px-2 py-1 font-medium whitespace-nowrap">
                                  {col}
                                </th>
                              ))}
                            </tr>
                          </thead>
                          <tbody>
                            {turn.answer.rows.map((row, rowIdx) => (
                              <tr key={rowIdx} className="border-b border-border/60 last:border-0">
                                {turn.answer!.columns.map((col) => (
                                  <td key={col} className="px-2 py-1 whitespace-nowrap">
                                    {String(row[col] ?? "—")}
                                  </td>
                                ))}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    )}
                    {turn.answer.warnings.length > 0 && (
                      <p className="text-xs text-amber-600 dark:text-amber-400">
                        {turn.answer.warnings.join(" ")}
                      </p>
                    )}
                  </CardContent>
                </Card>
              )}
            </div>
          ))}
        </div>
      </div>

      <div className="flex gap-2">
        <Input
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") submit();
          }}
          placeholder="Ask the network…"
          disabled={!asOf}
        />
        <Button onClick={submit} disabled={!asOf || isLoading}>
          {isLoading ? (
            <Loader2 className="size-4 animate-spin" />
          ) : (
            <SendHorizonal className="size-4" />
          )}
        </Button>
      </div>
    </div>
  );
}
