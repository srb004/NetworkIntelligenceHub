"use client";

/** "Ask the Network" chat mutation: submit a question, get back a table + summary. */

import { useCallback, useState } from "react";

import { postAsk } from "@/lib/api";
import type { AskAnswer } from "@/lib/types";

export interface AskTurn {
  question: string;
  answer: AskAnswer | null;
  error: string | null;
}

export function useAsk(asOf: string | null) {
  const [turns, setTurns] = useState<AskTurn[]>([]);
  const [isLoading, setIsLoading] = useState(false);

  const ask = useCallback(
    async (question: string) => {
      if (!asOf) return;
      setIsLoading(true);
      try {
        const answer = await postAsk(question, asOf);
        setTurns((prev) => [...prev, { question, answer, error: null }]);
      } catch (err) {
        setTurns((prev) => [
          ...prev,
          { question, answer: null, error: (err as Error).message },
        ]);
      } finally {
        setIsLoading(false);
      }
    },
    [asOf],
  );

  return { turns, ask, isLoading };
}
