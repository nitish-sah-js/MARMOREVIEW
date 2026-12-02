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
  setCorners: (c: Corners) => void;
  wholePhoto: () => void;
  confirm: () => Promise<void>;
  asItIs: () => void;
  close: () => void;
}

/** The size of the copy the server looks at (its own limit for finding the tile). */
const DETECT_SIDE = 1600;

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
    const answer = await api.detectTile(copy);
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
    setStep("saving");
    const ratio = aspect.current ?? 1;
    let previewUrl: string | null = null;
    try {
      const blob = await api.previewTile(small.current ?? f, corners, ratio);
      previewUrl = URL.createObjectURL(blob);
    } catch {
      // the corners are what matters; the preview is a courtesy
    }
    done.current({ file: f, corners, previewUrl, aspect: aspect.current, sharp });
    close();
  }, [corners, sharp, close]);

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
    setCorners,
    wholePhoto: () => setCorners(WHOLE_PHOTO),
    confirm,
    asItIs,
    close,
  };
}
