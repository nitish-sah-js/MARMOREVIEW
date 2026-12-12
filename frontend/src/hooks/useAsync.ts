import { useCallback, useState } from "react";

export interface Async {
  /** A request is on its way: its button waits. */
  busy: boolean;
  /** What the last request said went wrong, as a sentence. */
  error: string | null;
  setError: (message: string | null) => void;
  /**
   * Run a request: busy while it runs, its error kept as a sentence. Answers what the
   * request answered, or `undefined` when it failed (the error says why).
   */
  run: <T>(work: () => Promise<T>, fallback?: string) => Promise<T | undefined>;
}

/**
 * The three things every request from a button needs, written once: the button waits,
 * the last error is cleared when a new request starts, and a failure is a sentence the
 * page can show (`ApiError` already carries the server's own words).
 */
export function useAsync(): Async {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const run = useCallback(async <T,>(work: () => Promise<T>, fallback = "That did not work."): Promise<T | undefined> => {
    setBusy(true);
    setError(null);
    try {
      return await work();
    } catch (e) {
      setError(e instanceof Error && e.message ? e.message : fallback);
      return undefined;
    } finally {
      setBusy(false);
    }
  }, []);

  return { busy, error, setError, run };
}
