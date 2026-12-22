import type { Room } from "../api";
import { usePreset } from "../hooks/usePreset";

/** The open room as a preset: "Save as preset" asks for a name; a room that is one says
 *  its name and can be taken off the presets again (the room itself stays). */
export function PresetButton({ room, onChange }: { room: Room; onChange: (preset: Room["preset"]) => void }) {
  const { busy, error, save, remove } = usePreset(room.id, onChange);
  const preset = room.preset;

  return (
    <div className="preset" role="group" aria-label="Preset">
      {preset ? (
        <>
          <span className="hint">
            {preset.shared ? "Demo room" : "Saved as a preset"}: <strong>{preset.name}</strong>
          </span>
          <button className="ghost small" disabled={busy} onClick={() => void remove()}>
            {preset.shared ? "Remove from the demo rooms" : "Remove from presets"}
          </button>
        </>
      ) : (
        <button className="ghost small" disabled={busy} onClick={() => void save()}>
          {busy ? "Saving…" : "Save as preset"}
        </button>
      )}
      {error && <span className="error">{error}</span>}
    </div>
  );
}
