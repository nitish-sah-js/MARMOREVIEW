import { useCallback, useEffect, useState } from "react";

import { api, type Kind } from "../api";
import { roomLink, type StoredLayer } from "../lib/restore";

/** How the link reached the person: the phone's share sheet, the clipboard, or neither
 *  (the link is shown to copy by hand: `navigator.clipboard` needs https). */
export type ShareOutcome = "shared" | "copied" | "shown";

export interface ShareState {
  /** The link last made (null: none yet, or the room or its tiles changed since). */
  link: string | null;
  outcome: ShareOutcome | null;
  busy: boolean;
  error: string | null;
  share: () => Promise<void>;
}

/**
 * A seller's share link for the room on screen: a share of the room with the products
 * laid on it (`POST /api/rooms/{id}/shares`), then the room's own link with its token,
 * handed to the phone's share sheet, else the clipboard, else shown as text.
 *
 * The same room with the same tiles makes one share, however often the button is
 * pressed; another look of them (layout, grout, edge) needs no new share, only a new link.
 */
export function useShare(roomId: string, kind: Kind, layers: StoredLayer[], skirting: boolean): ShareState {
  const [link, setLink] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<ShareOutcome | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [made, setMade] = useState<{ key: string; token: string } | null>(null);

  const ids = [...new Set(layers.map((l) => l.p))];
  const key = `${roomId}:${[...ids].sort().join(",")}`;
  const linkKey = JSON.stringify([roomId, kind, layers, skirting]);

  // The link shown is the room as it was shared: once the room changes, it is gone.
  useEffect(() => {
    setLink(null);
    setOutcome(null);
    setError(null);
  }, [linkKey]);

  const share = useCallback(async () => {
    if (ids.length === 0) return;
    setBusy(true);
    setError(null);
    setOutcome(null);
    try {
      const token = made?.key === key ? made.token : (await api.createShare(roomId, ids)).token;
      setMade({ key, token });
      const url = `${window.location.origin}${window.location.pathname}${roomLink(roomId, kind, layers, skirting, token)}`;
      setLink(url);
      // The link is made and shown: the button is free again even while a share sheet is
      // open (its promise may stay pending for as long as the sheet is up, or for ever).
      setBusy(false);
      setOutcome(await deliver(url));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }, [key, linkKey, made]); // `key` and `linkKey` stand for the room, the kind, the layers and the skirting

  return { link, outcome, busy, error, share };
}

/** Hand the link on: the share sheet where there is one, else the clipboard, else it is
 *  only shown. Closing the share sheet without sharing is not a failure: the link is shown. */
async function deliver(url: string): Promise<ShareOutcome> {
  // The share sheet is a phone's way; on a computer it opens a system dialog nobody
  // expects, so there the clipboard is tried first.
  const touch = typeof window.matchMedia === "function" && window.matchMedia("(pointer: coarse)").matches;
  if (touch && typeof navigator.share === "function") {
    try {
      await navigator.share({ title: "Your room", url });
      return "shared";
    } catch (e) {
      if ((e as Error).name === "AbortError") return "shown";
      // another refusal (not allowed here): try the clipboard
    }
  }
  try {
    if (!navigator.clipboard?.writeText) return "shown";
    await navigator.clipboard.writeText(url);
    return "copied";
  } catch {
    return "shown";
  }
}
