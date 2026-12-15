import { useCallback } from "react";

import { api, type Room } from "../api";
import { useAsync } from "./useAsync";

/**
 * The open room as a preset: saved under a name the person types, and taken off the
 * presets again. `onChange` gets what the room is called now (null: not a preset).
 */
export function usePreset(roomId: string, onChange: (preset: Room["preset"]) => void) {
  const { busy, error, run } = useAsync();

  const save = useCallback(async () => {
    const name = window.prompt("A name for this preset (the room is picked by it):")?.trim();
    if (!name) return;
    const saved = await run(() => api.savePreset(roomId, name));
    if (saved) onChange({ name: saved.name, shared: saved.shared });
  }, [roomId, run, onChange]);

  const remove = useCallback(async () => {
    if (await run(() => api.removePreset(roomId))) onChange(null);
  }, [roomId, run, onChange]);

  return { busy, error, save, remove };
}
