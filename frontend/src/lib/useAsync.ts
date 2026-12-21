import { useCallback, useEffect, useRef, useState } from "react";

export type AsyncState<T> = {
  data: T | null;
  error: string | null;
  loading: boolean;
  reload: () => Promise<void>;
  setData: (value: T | null) => void;
};

/**
 * Load data for a component and reload when `deps` change.
 * Stale responses from earlier calls are ignored.
 */
export function useAsync<T>(loader: () => Promise<T>, deps: unknown[]): AsyncState<T> {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const callId = useRef(0);
  const loaderRef = useRef(loader);
  loaderRef.current = loader;

  const reload = useCallback(async () => {
    const id = ++callId.current;
    setLoading(true);
    try {
      const next = await loaderRef.current();
      if (id === callId.current) {
        setData(next);
        setError(null);
      }
    } catch (err) {
      if (id === callId.current) setError(err instanceof Error ? err.message : "Something went wrong.");
    } finally {
      if (id === callId.current) setLoading(false);
    }
  }, []);

  useEffect(() => {
    void reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps);

  return { data, error, loading, reload, setData };
}

export type PollingState = {
  /** True once polling stopped after `maxMs` while still active. */
  stalled: boolean;
  /** Poll now and start a new `maxMs` window. */
  resume: () => void;
};

/**
 * Poll `fn` every `ms` while `active` is true. Ticks are skipped while the tab
 * is hidden (an idle tab should not keep a free-plan backend awake) and one
 * runs as soon as it is visible again. With `maxMs`, polling stops after that
 * long and reports `stalled` until `resume()` or until `active` turns false.
 */
export function usePolling(fn: () => void, ms: number, active: boolean, maxMs?: number): PollingState {
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const [stalled, setStalled] = useState(false);
  const [round, setRound] = useState(0);

  useEffect(() => {
    if (!active) setStalled(false);
  }, [active]);

  useEffect(() => {
    if (!active || stalled) return undefined;
    const started = Date.now();
    const tick = () => {
      if (maxMs !== undefined && Date.now() - started >= maxMs) {
        setStalled(true);
        return;
      }
      if (document.visibilityState === "visible") fnRef.current();
    };
    const handle = window.setInterval(tick, ms);
    const onVisibility = () => {
      if (document.visibilityState === "visible") tick();
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.clearInterval(handle);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [ms, active, stalled, round, maxMs]);

  const resume = useCallback(() => {
    setStalled(false);
    setRound((value) => value + 1);
    fnRef.current();
  }, []);

  return { stalled, resume };
}

export function useDebounced<T>(value: T, ms = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const handle = window.setTimeout(() => setDebounced(value), ms);
    return () => window.clearTimeout(handle);
  }, [value, ms]);
  return debounced;
}
