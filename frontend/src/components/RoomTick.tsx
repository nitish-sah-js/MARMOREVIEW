import type { AdminRoom } from "../api";

type State = "off" | "on" | "again";
type Saved = Pick<AdminRoom, "in_benchmark" | "changed_since" | "held_out">;

const stateOf = (r: Saved): State => (!r.in_benchmark ? "off" : r.changed_since ? "again" : "on");

/** Whether the model is trained on this room, in words. */
export function trainingLine(r: Saved): string {
  const state = stateOf(r);
  if (state === "off") return "Not used for training";
  if (state === "again") return "Fixed again since it was ticked: not used for training until you tick it again";
  return r.held_out ? "Correct. A test room: it judges the model, so it is never trained on" : "Used for training";
}

const WHAT: Record<State, string> = {
  off: "Click if every surface of this room is correct.",
  on: "Click to take it out.",
  again: "Click to save it as it is now.",
};

/** The tick in a room card's corner: "This room is correct" without opening the room.
 *  Green: saved, and trained on. Amber: fixed again since, so left out until ticked again. */
export function RoomTick({ room, busy, onClick }: { room: AdminRoom; busy: boolean; onClick: () => void }) {
  const state = stateOf(room);
  const scanned = room.scan_status === "ok";
  const title = !scanned
    ? "This room was not scanned: there is nothing to save."
    : busy
      ? "Saving…"
      : `${trainingLine(room)}. ${WHAT[state]}`;
  return (
    <button
      type="button"
      className={`tick ${state}`}
      aria-pressed={state === "on"}
      aria-busy={busy}
      aria-label={`This room is correct (${new Date(room.created_at).toLocaleString()})`}
      title={title}
      disabled={busy || (!scanned && state === "off")}
      onClick={onClick}
    >
      <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
        <path d="M5 12.5l4.5 4.5L19 7.5" fill="none" stroke="currentColor" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    </button>
  );
}
