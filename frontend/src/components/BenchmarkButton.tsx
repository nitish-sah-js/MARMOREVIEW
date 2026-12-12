import type { Scan } from "../api";
import { useBenchmark } from "../hooks/useBenchmark";

/** The admin's "This room is correct": saves the room's surfaces, as they are now, as
 *  ground truth for the real-room benchmark (`scripts/benchmark.py --run`). Press it
 *  only when every surface is right: the benchmark trusts it completely. */
export function BenchmarkButton({ roomId, scan }: { roomId: string; scan: Scan | null | undefined }) {
  const { status, busy, error, act } = useBenchmark(roomId, scan);

  if (!status && !error) return null;
  const rooms = status ? `${status.rooms} room${status.rooms === 1 ? "" : "s"}` : "";

  return (
    <div className="benchmark" role="group" aria-label="Benchmark">
      {status && !status.in_benchmark && (
        <>
          <button className="small" disabled={busy || !scan} onClick={() => act("add")}>
            {busy ? "Saving…" : "This room is correct"}
          </button>
          <span className="hint">
            Saves every surface as it is now for the benchmark ({rooms} so far). Fix every wrong surface first.
          </span>
        </>
      )}
      {status?.in_benchmark && (
        <>
          <span className={status.changed_since ? "error" : "hint"}>
            {status.changed_since
              ? "Fixed again after it was saved to the benchmark: save it again."
              : "Saved to the benchmark."}{" "}
            {rooms} in it.
          </span>
          <div className="row">
            <button className="small" disabled={busy} onClick={() => act("add")}>
              {busy ? "Saving…" : "Save again"}
            </button>
            <button className="ghost small" disabled={busy} onClick={() => act("remove")}>
              Remove
            </button>
          </div>
        </>
      )}
      {error && <span className="error">{error}</span>}
    </div>
  );
}
