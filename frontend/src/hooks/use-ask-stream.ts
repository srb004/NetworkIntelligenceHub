"use client";

/**
 * Ask the Network's live agent chat: one turn per question, each streaming
 * its own tool-call trace before resolving to a final answer.
 *
 * Where this sits in the flow:
 *   nih.api.routers.ask (SSE: `event: trace`*, then `event: answer`) ->
 *   [this hook] -> the Ask the Network page.
 *
 * Unlike Root Cause AI's single-investigation `useRcaStream`, this hook
 * keeps every turn's trace (not just the latest), since earlier turns stay
 * visible in the chat history rather than being replaced.
 */

import { useCallback, useRef, useState } from "react";

import { apiBaseUrl } from "@/lib/api";
import { streamSse } from "@/lib/sse";
import type { AskAgentAnswer, AskChatTurn, TraceEvent } from "@/lib/types";

export interface AskTurn {
  id: number;
  question: string;
  trace: TraceEvent[];
  status: "thinking" | "done" | "error";
  final: AskAgentAnswer | null;
  error: string | null;
}

export interface UseAskStreamResult {
  turns: AskTurn[];
  ask: (question: string, asOf: string) => Promise<void>;
  isThinking: boolean;
}

/** Only the last 6 turns are resent as conversation memory (defensive client-side cap). */
const MAX_HISTORY_TURNS = 6;

export function useAskStream(): UseAskStreamResult {
  const [turns, setTurns] = useState<AskTurn[]>([]);
  const [isThinking, setIsThinking] = useState(false);
  const turnIdRef = useRef(0);

  const updateTurn = useCallback((id: number, patch: Partial<AskTurn>) => {
    setTurns((prev) => prev.map((t) => (t.id === id ? { ...t, ...patch } : t)));
  }, []);

  const ask = useCallback(
    async (question: string, asOf: string) => {
      const id = ++turnIdRef.current;
      const history: AskChatTurn[] = turns
        .filter((t) => t.final)
        .slice(-MAX_HISTORY_TURNS)
        .map((t) => ({ question: t.question, answer: t.final!.answer }));

      setTurns((prev) => [
        ...prev,
        { id, question, trace: [], status: "thinking", final: null, error: null },
      ]);
      setIsThinking(true);

      try {
        for await (const message of streamSse(`${apiBaseUrl()}/api/ask/stream`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ question, as_of: asOf, history }),
        })) {
          if (message.event === "trace") {
            const event = JSON.parse(message.data) as TraceEvent;
            setTurns((prev) =>
              prev.map((t) => (t.id === id ? { ...t, trace: [...t.trace, event] } : t)),
            );
          } else if (message.event === "answer") {
            const final = JSON.parse(message.data) as AskAgentAnswer;
            updateTurn(id, { status: "done", final });
          } else if (message.event === "error") {
            const parsed = JSON.parse(message.data) as { message: string };
            updateTurn(id, { status: "error", error: parsed.message });
          }
        }
      } catch (err) {
        updateTurn(id, { status: "error", error: (err as Error).message });
      } finally {
        setIsThinking(false);
      }
    },
    [turns, updateTurn],
  );

  return { turns, ask, isThinking };
}
