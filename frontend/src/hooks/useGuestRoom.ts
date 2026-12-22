import { useEffect, useState } from "react";

import { api, type Room } from "../api";
import { PHONE_ASK_MS } from "../lib/phoneUpload";

/**
 * The room of the photo a phone sent (`visit`: the phone's; null: nobody is waiting for it), asked
 * for until it is there: the computer scans the photo, and the phone's own copy follows a few
 * seconds later. `not` is a room the visit had before the photo.
 */
export function useGuestRoom(visit: string | null, not?: string): Room | null {
  const [found, setFound] = useState<{ visit: string; room: Room } | null>(null);

  useEffect(() => {
    if (!visit) return;
    let live = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const ask = async () => {
      const room = await api.guestRoom().then((a) => a.room, () => null); // the network for a moment: asked again
      if (!live) return;
      if (room && room.id !== not) setFound({ visit, room });
      else timer = setTimeout(() => void ask(), PHONE_ASK_MS);
    };
    void ask();
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [visit, not]);

  return found && found.visit === visit ? found.room : null;
}
