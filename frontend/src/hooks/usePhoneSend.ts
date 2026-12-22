import { useEffect, useRef, useState } from "react";

import { api, ApiError } from "../api";
import { useAuth } from "../auth";
import { PHONE_SLOW_MS, photoForComputer } from "../lib/phoneUpload";
import { useGuestRoom } from "./useGuestRoom";

/** `ended`: the code was used, or is too old. */
export type PhoneSendState = "checking" | "ready" | "sending" | "sent" | "ended";

const isEnded = (e: unknown) => e instanceof ApiError && e.status === 401;

/**
 * The phone's side of the QR: the code checked when the page opens, then one photo sent with it.
 * With the code comes a visit (`visit`): the phone may see the seller's tiles, and once the photo
 * it sent is scanned on the computer, `room` is its own copy of that room (`slow`: it is long in
 * coming). A page loaded again after its code was used has the room too.
 */
export function usePhoneSend(code: string) {
  const { user, refresh } = useAuth();
  const [state, setState] = useState<PhoneSendState>(code ? "checking" : "ended");
  const [error, setError] = useState<string | null>(null);
  const [slow, setSlow] = useState(false);
  const busy = useRef(false);
  // the account is asked for again once the visit has started: the tiles are read with it.
  // A page loaded again after its code was used still has the visit it had
  const [started, setStarted] = useState(false);
  const visit = !!user && (started || user.role === "guest");
  const [earlier, setEarlier] = useState<string>(); // a room this visit had before the photo
  const room = useGuestRoom(visit && (state === "sent" || state === "ended") ? user.id : null, earlier);

  useEffect(() => {
    if (!code) return;
    let live = true;
    api.phoneOpened(code).then(
      (answer) => {
        if (!live) return;
        setState("ready");
        if (answer.visit) {
          setStarted(true);
          void refresh();
        }
      },
      // no answer is not "ended": sending the photo asks again
      (e) => live && setState(isEnded(e) ? "ended" : "ready"),
    );
    return () => {
      live = false;
    };
  }, [code, refresh]);

  useEffect(() => {
    if (state !== "sent") return;
    const timer = setTimeout(() => setSlow(true), PHONE_SLOW_MS);
    return () => clearTimeout(timer);
  }, [state]);

  async function send(file: File | undefined) {
    if (!file || busy.current) return;
    busy.current = true;
    setError(null);
    setState("sending");
    try {
      const photo = await photoForComputer(file);
      if (visit) setEarlier(await api.guestRoom().then((a) => a.room?.id, () => undefined));
      await api.sendPhonePhoto(code, photo);
      setState("sent");
    } catch (e) {
      if (isEnded(e)) setState("ended");
      else {
        setState("ready");
        setError((e as Error).message);
      }
    } finally {
      busy.current = false;
    }
  }

  return { state, error, send, visit, room, slow };
}
