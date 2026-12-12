import { useCallback, useEffect, useState } from "react";

import { api, type BenchmarkStatus, type Scan } from "../api";
import { useAsync } from "./useAsync";

/**
 * A room's place in the real-room benchmark (the admin's). It is asked again whenever
 * the scan changes: a fix after saving makes the saved copy old.
 */
export function useBenchmark(roomId: string, scan: Scan | null | undefined) {
  const [status, setStatus] = useState<BenchmarkStatus | null>(null);
  const { busy, error, setError, run } = useAsync();

  useEffect(() => {
    let live = true;
    setError(null);
    api.benchmarkStatus(roomId).then(
      (s) => live && setStatus(s),
      () => live && setError("Could not check the benchmark."),
    );
    return () => {
      live = false;
    };
  }, [roomId, scan, setError]);

  /** Save the room as it is now as ground truth (again, if it is in), or take it out. */
  const act = useCallback(
    async (what: "add" | "remove") => {
      const next = await run(() => (what === "add" ? api.benchmarkAdd(roomId) : api.benchmarkRemove(roomId)));
      if (next) setStatus(next);
    },
    [roomId, run],
  );

  return { status, busy, error, act };
}
