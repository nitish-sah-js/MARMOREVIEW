import { useEffect, useRef, useState } from "react";

import { api, ApiError } from "../api";
import { photoForComputer } from "../lib/phoneUpload";

/** `ended`: the code was used, or is too old. */
export type PhoneSendState = "checking" | "ready" | "sending" | "sent" | "ended";

const isEnded = (e: unknown) => e instanceof ApiError && e.status === 401;

/** The phone's side of the QR: the code checked when the page opens, then one photo sent with it. */
export function usePhoneSend(code: string) {
  const [state, setState] = useState<PhoneSendState>(code ? "checking" : "ended");
  const [error, setError] = useState<string | null>(null);
  const busy = useRef(false);

  useEffect(() => {
    if (!code) return;
    let live = true;
    api.phoneOpened(code).then(
      () => live && setState("ready"),
      // no answer is not "ended": sending the photo asks again
      (e) => live && setState(isEnded(e) ? "ended" : "ready"),
    );
    return () => {
      live = false;
    };
  }, [code]);

  async function send(file: File | undefined) {
    if (!file || busy.current) return;
    busy.current = true;
    setError(null);
    setState("sending");
    try {
      await api.sendPhonePhoto(code, await photoForComputer(file));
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

  return { state, error, send };
}
