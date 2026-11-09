"use client";

/**
 * Small shared "fetch on mount / on dependency change" hook.
 *
 * Where this sits in the flow:
 *   src/lib/api.ts (one function per endpoint) -> [this hook] -> every
 *   per-resource hook in this folder -> page components (which stay
 *   presentational, per the coding-standards skill).
 */

import { useEffect, useState } from "react";

export interface AsyncState<T> {
  data: T | null;
  error: Error | null;
  isLoading: boolean;
}

/**
 * Run `fetcher` whenever `deps` changes, tracking loading/error/data state.
 *
 * `fetcher` returning `null` (rather than a promise) skips the call entirely
 * -- used when a required input (e.g. `as_of`) isn't ready yet.
 */
export function useAsync<T>(
  fetcher: () => Promise<T> | null,
  deps: React.DependencyList,
): AsyncState<T> {
  const [state, setState] = useState<AsyncState<T>>({
    data: null,
    error: null,
    isLoading: true,
  });

  useEffect(() => {
    const promise = fetcher();
    if (promise === null) {
      // A required input (e.g. as_of) isn't ready yet -- settle to "not loading"
      // rather than leaving callers in a perpetual loading state.
      // eslint-disable-next-line react-hooks/set-state-in-effect
      setState({ data: null, error: null, isLoading: false });
      return;
    }
    let cancelled = false;
    setState((prev) => ({ ...prev, isLoading: true, error: null }));
    promise
      .then((data) => {
        if (!cancelled) setState({ data, error: null, isLoading: false });
      })
      .catch((error: Error) => {
        if (!cancelled) setState({ data: null, error, isLoading: false });
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return state;
}
