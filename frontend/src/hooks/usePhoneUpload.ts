import { useEffect, useRef, useState } from "react";

import { api, ApiError } from "../api";
import { PHONE_ASK_MS, PHONE_RETRY_MS, phoneLink } from "../lib/phoneUpload";

export type PhoneQrState =
  | { at: "starting" }
  /** The QR to show, and whether a phone has opened it. */
  | { at: "ready"; link: string; opened: boolean }
  | { at: "arrived" }
  /** Opened as `localhost`, and the server was not told its public address. */
  | { at: "no-address" }
  | { at: "failed" };

/**
 * The computer's side of the QR: a code while `active`, a new one when it ends, and the
 * phone's photo handed on once (`onPhoto`, with the phone's visit). Leaving ends the code, so a phone that is late
 * is told to scan again instead of sending a photo to nobody.
 */
export function usePhoneUpload(active: boolean, onPhoto: (file: File, visit?: string) => void): PhoneQrState {
  const [state, setState] = useState<PhoneQrState>({ at: "starting" });
  const give = useRef(onPhoto);
  give.current = onPhoto;

  useEffect(() => {
    if (!active) return;
    let live = true;
    let id: string | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const later = (what: () => Promise<void>, ms: number) => {
      if (live) timer = setTimeout(() => void what(), ms);
    };
    /** Not waited for: a code nobody ends, ends by itself. */
    const end = (which: string) => void api.endPhoneLink(which).catch(() => undefined);

    async function start() {
      try {
        const made = await api.createPhoneLink();
        if (!live) return end(made.id);
        const link = phoneLink(made.code, made.public_url, window.location);
        if (!link) {
          setState({ at: "no-address" });
          return end(made.id);
        }
        id = made.id;
        setState({ at: "ready", link, opened: false });
        later(ask, PHONE_ASK_MS);
      } catch {
        if (live) setState({ at: "failed" });
        later(start, PHONE_RETRY_MS);
      }
    }

    async function ask() {
      const mine = id;
      if (!mine) return;
      try {
        const { state: now, visit } = await api.phoneLinkState(mine);
        if (!live) return;
        if (now === "arrived") {
          setState({ at: "arrived" });
          const photo = await api.phoneLinkPhoto(mine);
          if (!live) return;
          id = null;
          end(mine);
          give.current(new File([photo], "phone.jpg", { type: photo.type || "image/jpeg" }), visit ?? undefined);
          return;
        }
        if (now === "opened") setState((s) => (s.at === "ready" && !s.opened ? { ...s, opened: true } : s));
      } catch (e) {
        if (!live) return;
        if (e instanceof ApiError && e.status === 404) {
          id = null; // it ended: a new one
          return start();
        }
        // anything else (the network for a moment): asked again
      }
      later(ask, PHONE_ASK_MS);
    }

    setState({ at: "starting" });
    void start();
    return () => {
      live = false;
      clearTimeout(timer);
      if (id) end(id);
    };
  }, [active]);

  return state;
}
