/**
 * The tile scan's logic: a photo in, the tile's corners agreed with the seller, and the
 * result handed to the form (`onDone`). The scanner (`components/TileScanner.tsx`) only
 * renders what this hands it.
 *
 * The server finds the tile on a small copy of the photo (1600 px); the original travels
 * with the upload (shrunk to the server's own 4096 px, `lib/image.shrinkForUpload`), and the
 * server cuts the tile from it.
 */
import { useCallback, useEffect, useRef, useState } from "react";

import { api } from "../api";
import { downscaleImage, UnreadablePhotoError } from "../lib/image";
import { isTyping } from "../lib/keys";
import { type Corners, WHOLE_PHOTO } from "../lib/tileOutline";

/** What the scan gives the form. `corners` null: the photo is used as it is. */
export interface ScanResult {
  file: File;
  corners: Corners | null;
  previewUrl: string | null;
  aspect: number | null;
  sharp: boolean | null;
}

export interface TileScan {
  step: "closed" | "camera" | "finding" | "adjust" | "saving";
  /** the small copy, to draw the corners on */
  photoUrl: string | null;
  corners: Corners;
  found: boolean;
  sharp: boolean | null;
  error: string | null;
  openCamera: () => void;
  /** A photo from the scanner (the shutter, or its own chooser): always ends on the corners. */
  choose: (file: File) => Promise<void>;
  /** A photo picked in the form: opens the corners only when a tile was found in it, and
   *  only asks (`waiting`) when the seller is typing in a field meanwhile. */
  offer: (file: File) => Promise<void>;
  /** The shutter: `take` makes the photo; cancelling meanwhile drops it, a failure is said. */
  shoot: (take: () => Promise<File>) => Promise<void>;
  setCorners: (c: Corners) => void;
  wholePhoto: () => void;
  confirm: () => Promise<void>;
  asItIs: () => void;
  close: () => void;
}

/** The scan as the form sees it too: what it says while a picked photo is looked at. */
export interface TileScanFlow extends TileScan {
  /** A photo picked in the form is being looked at for a tile (the form says so). */
  looking: boolean;
  /** A tile was found while the seller was typing: the form asks before the corners open. */
  waiting: boolean;
  /** Why the photo picked in the form cannot be used (it cannot be opened here). */
  offerError: string | null;
  /** The seller wants to see the tile that was found: the corners open. */
  review: () => void;
  /** The seller keeps the photo as it is: the tile that was found is forgotten. */
  dismiss: () => void;
}

/** The size of the copy the server looks at (its own limit for finding the tile). */
const DETECT_SIDE = 1600;

/** How long the scan waits for the server before it goes on without it (a seller is never stuck). */
export const SCAN_TIMEOUT_MS = 25_000;

/** The promise, or a failure with `message` once SCAN_TIMEOUT_MS has passed. */
function inTime<T>(p: Promise<T>, message: string): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error(message)), SCAN_TIMEOUT_MS);
    p.then(
      (v) => {
        clearTimeout(timer);
        resolve(v);
      },
      (e) => {
        clearTimeout(timer);
        reject(e);
      },
    );
  });
}

/** Whether the corners are the whole photo: then there is nothing to cut out. */
function isWholePhoto(c: Corners): boolean {
  return c.every(([x, y], i) => Math.abs(x - WHOLE_PHOTO[i][0]) < 1e-6 && Math.abs(y - WHOLE_PHOTO[i][1]) < 1e-6);
}

export function useTileScan(onDone: (r: ScanResult) => void): TileScanFlow {
  const [step, setStep] = useState<TileScan["step"]>("closed");
  const [photoUrl, setPhotoUrl] = useState<string | null>(null);
  const [corners, setCorners] = useState<Corners>(WHOLE_PHOTO);
  const [found, setFound] = useState(false);
  const [sharp, setSharp] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [looking, setLooking] = useState(false);
  const [waiting, setWaiting] = useState(false);
  const [offerError, setOfferError] = useState<string | null>(null);
  const file = useRef<File | null>(null);
  const small = useRef<Blob | null>(null);
  const aspect = useRef<number | null>(null);
  // one request at a time: a later photo wins, and the answer about an earlier one is dropped
  const asked = useRef(0);
  const done = useRef(onDone);
  done.current = onDone;

  const showPhoto = useCallback((blob: Blob | null) => {
    setPhotoUrl((old) => {
      if (old) URL.revokeObjectURL(old);
      return blob ? URL.createObjectURL(blob) : null;
    });
  }, []);
  useEffect(() => () => {
    setPhotoUrl((old) => {
      if (old) URL.revokeObjectURL(old);
      return null;
    });
  }, []);

  const close = useCallback(() => {
    asked.current++;
    setStep("closed");
    setError(null);
    setLooking(false);
    setWaiting(false);
    setOfferError(null);
    showPhoto(null);
  }, [showPhoto]);

  /** Shrink the photo and ask the server where the tile is. */
  const find = useCallback(async (f: File) => {
    const copy = await downscaleImage(f, DETECT_SIDE);
    const answer = await inTime(
      api.detectTile(copy),
      "The server took too long to find the tile. Drag the corners onto it.",
    );
    return { copy, answer };
  }, []);

  const choose = useCallback(
    async (f: File) => {
      const n = ++asked.current;
      file.current = f;
      setStep("finding");
      setError(null);
      try {
        const { copy, answer } = await find(f);
        if (n !== asked.current) return;
        small.current = copy;
        showPhoto(copy);
        setCorners(answer.corners);
        setFound(answer.found);
        setSharp(answer.sharp);
        aspect.current = answer.aspect;
      } catch (e) {
        if (n !== asked.current) return;
        if (e instanceof UnreadablePhotoError) {
          // nothing to drag corners on: back to the camera and the choosers, with the reason
          setError(e.message);
          setStep("camera");
          return;
        }
        // the seller can still drag the corners, or use the photo as it is
        small.current = f;
        showPhoto(f);
        setCorners(WHOLE_PHOTO);
        setFound(false);
        setSharp(null);
        aspect.current = null;
        setError((e as Error).message);
      }
      setStep("adjust");
    },
    [find, showPhoto],
  );

  const offer = useCallback(
    async (f: File) => {
      const n = ++asked.current;
      setLooking(true);
      setWaiting(false);
      setOfferError(null);
      try {
        const { copy, answer } = await find(f);
        if (n !== asked.current) return;
        setLooking(false);
        if (!answer.found) return;
        file.current = f;
        small.current = copy;
        showPhoto(copy);
        setCorners(answer.corners);
        setFound(true);
        setSharp(answer.sharp);
        aspect.current = answer.aspect;
        setError(null);
        // a full-screen editor over a field being typed in is a surprise: ask in the form first
        if (isTyping(document.activeElement)) setWaiting(true);
        else setStep("adjust");
      } catch (e) {
        if (n !== asked.current) return;
        setLooking(false);
        // a photo this browser cannot open is said; any other failure changes nothing (the
        // photo is uploaded as it is, as before the scanner existed)
        if (e instanceof UnreadablePhotoError) setOfferError(e.message);
      }
    },
    [find, showPhoto],
  );

  const confirm = useCallback(async () => {
    const f = file.current;
    if (!f) return;
    // the whole photo has nothing to cut out: it is uploaded as before (cut to the tile's
    // shape by the renderer), never stretched to the size typed
    if (isWholePhoto(corners)) {
      done.current({ file: f, corners: null, previewUrl: null, aspect: null, sharp: null });
      close();
      return;
    }
    const n = asked.current;
    setStep("saving");
    const ratio = aspect.current ?? 1;
    let previewUrl: string | null = null;
    try {
      const blob = await inTime(api.previewTile(small.current ?? f, corners, ratio), "The preview took too long.");
      previewUrl = URL.createObjectURL(blob);
    } catch {
      // the corners are what matters; the preview is a courtesy
    }
    if (n !== asked.current) {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
      return; // cancelled meanwhile
    }
    done.current({ file: f, corners, previewUrl, aspect: aspect.current, sharp });
    close();
  }, [corners, sharp, close]);

  const shoot = useCallback(
    async (take: () => Promise<File>) => {
      const n = asked.current;
      let f: File;
      try {
        f = await take();
      } catch (e) {
        if (n === asked.current) setError((e as Error).message);
        return;
      }
      if (n !== asked.current) return; // the scanner was closed while the photo was taken
      await choose(f);
    },
    [choose],
  );

  const asItIs = useCallback(() => {
    const f = file.current;
    if (f) done.current({ file: f, corners: null, previewUrl: null, aspect: null, sharp: null });
    close();
  }, [close]);

  return {
    step,
    photoUrl,
    corners,
    found,
    sharp,
    error,
    looking,
    waiting,
    offerError,
    review: () => {
      setWaiting(false);
      setStep("adjust");
    },
    dismiss: () => {
      setWaiting(false);
      showPhoto(null);
    },
    openCamera: () => {
      setError(null);
      setStep("camera");
    },
    choose,
    offer,
    shoot,
    setCorners,
    wholePhoto: () => setCorners(WHOLE_PHOTO),
    confirm,
    asItIs,
    close,
  };
}
