import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";

/**
 * Calls `tick` now and then again `everyMs` after each call has finished (never two at once), while
 * the tab is visible (the first call always happens). A slow server therefore slows the polling down instead of stacking requests.
 */
export function usePoll(tick: () => Promise<unknown>, everyMs: number | undefined, deps: unknown[]) {
  useEffect(() => {
    let stopped = false;
    let timer: number | undefined;
    const loop = async (first = false) => {
      if (stopped) return;
      if (first || !document.hidden) await tick();
      if (!stopped && everyMs) timer = window.setTimeout(loop, everyMs);
    };
    loop(true);
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);
}

/** Fetches `path`, optionally polling. Keeps showing the last data while a refresh fails. */
export function useApi<T>(path: string | null, pollMs?: number) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [loading, setLoading] = useState(path !== null);
  const current = useRef(path);
  current.current = path;
  // Responses are applied in the order their requests started: a late answer to an older request
  // (a reload racing the poll) never replaces a newer one.
  const started = useRef(0);
  const applied = useRef(0);

  const load = useCallback(async () => {
    if (!path) return;
    const mine = ++started.current;
    try {
      const result = await api<T>(path);
      if (current.current === path && mine > applied.current) {
        applied.current = mine;
        setData(result);
        setError(null);
      }
    } catch (e) {
      if (current.current === path && mine > applied.current) setError(e instanceof ApiError ? e : new ApiError(0, String(e)));
    } finally {
      if (current.current === path) setLoading(false);
    }
  }, [path]);

  useEffect(() => {
    setData(null);
    setError(null);
    setLoading(path !== null);
  }, [path]);
  usePoll(load, pollMs, [load, pollMs]);

  return { data, error, loading, reload: load, setData };
}
