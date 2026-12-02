/**
 * The tile scan's logic: a photo in, the tile's corners agreed with the seller, and the
 * result handed to the form (`onDone`). The scanner (`components/TileScanner.tsx`) only
 * renders what this hands it.
 *
 * The server finds the tile on a small copy of the photo (1600 px); the original travels
 * with the upload, and the server cuts the tile from it at full resolution.
 */
import { useCallback, useEffect, useRef, useState } from "react";

import { api } from "../api";
import { downscaleImage } from "../lib/image";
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
  /** A photo picked in the form: opens the corners only when a tile was found in it. */
  offer: (file: File) => Promise<void>;
  /** The shutter: `take` makes the photo; cancelling meanwhile drops it, a failure is said. */
  shoot: (take: () => Promise<File>) => Promise<void>;
  setCorners: (c: Corners) => void;
  wholePhoto: () => void;
  confirm: () => Promise<void>;
  asItIs: () => void;
  close: () => void;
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

export function useTileScan(onDone: (r: ScanResult) => void): TileScan {
  const [step, setStep] = useState<TileScan["step"]>("closed");
  const [photoUrl, setPhotoUrl] = useState<string | null>(null);
  const [corners, setCorners] = useState<Corners>(WHOLE_PHOTO);
  const [found, setFound] = useState(false);
  const [sharp, setSharp] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);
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
      try {
        const { copy, answer } = await find(f);
        if (n !== asked.current || !answer.found) return;
        file.current = f;
        small.current = copy;
        showPhoto(copy);
        setCorners(answer.corners);
        setFound(true);
        setSharp(answer.sharp);
        aspect.current = answer.aspect;
        setError(null);
        setStep("adjust");
      } catch {
        // nothing changes: the photo is uploaded as it is, as before the scanner existed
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
