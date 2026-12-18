import { useCallback, useState } from "react";

import { demoPhotoUrl } from "../lib/demoRooms";
import { useAsync } from "./useAsync";

/**
 * A demo room: its photo is fetched and handed on as a file, so it goes through the same
 * upload as a photo the seller picked (scan, depth, lighting). `opening` is the photo
 * being fetched, so its card can say so.
 */
export function useDemoRoom(onFile: (file: File) => void) {
  const { busy, error, run } = useAsync();
  const [opening, setOpening] = useState<number | null>(null);

  const open = useCallback(
    async (photo: number) => {
      setOpening(photo);
      const file = await run(async () => {
        const res = await fetch(demoPhotoUrl(photo, 1600));
        if (!res.ok) throw new Error("The demo room's photo could not be loaded.");
        const blob = await res.blob();
        return new File([blob], `demo-room-${photo}.jpg`, { type: blob.type || "image/jpeg" });
      }, "The demo room could not be opened.");
      setOpening(null);
      if (file) onFile(file);
    },
    [run, onFile],
  );

  return { busy, error, opening, open };
}
