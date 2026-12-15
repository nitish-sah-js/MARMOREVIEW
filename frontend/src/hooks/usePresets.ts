import { useCallback, useEffect, useState } from "react";

import { api, type Preset, type Room } from "../api";
import { useAsync } from "./useAsync";

/**
 * The rooms to start from: the signed-in person's own presets and the ones the admin
 * shares. Read again whenever `watch` changes (the open room was saved as a preset, or
 * taken off). Opening one answers with a room of the person's own, copied from it.
 */
export function usePresets(watch: unknown, onOpen: (room: Room) => void) {
  const [presets, setPresets] = useState<Preset[]>([]);
  const { busy, error, run } = useAsync();

  useEffect(() => {
    let live = true;
    api.listPresets().then(
      (list) => live && setPresets(Array.isArray(list) ? list : []),
      () => live && setPresets([]), // no list is not worth an error on the room's page
    );
    return () => {
      live = false;
    };
  }, [watch]);

  const open = useCallback(
    async (preset: Preset) => {
      const room = await run(() => api.openPreset(preset.id), "That room could not be opened.");
      if (room) onOpen(room);
    },
    [run, onOpen],
  );

  return { presets, busy, error, open };
}
