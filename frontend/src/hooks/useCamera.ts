/**
 * The phone's back camera, live, and a photo taken with it.
 *
 * A browser opens the camera only on https or on the address localhost; anywhere else (a
 * phone on the PC's LAN address) the state is "unavailable" and the scanner offers the
 * phone's own camera app (a file input with `capture`) and the photo chooser instead. The camera is released as soon as the scanner stops asking for it.
 */
import { useCallback, useEffect, useRef, useState } from "react";

import { imageSize, UPLOAD_SIDE } from "../lib/image";

export type CameraState = "starting" | "live" | "denied" | "unavailable";

interface Range {
  max?: number;
}
type StillCapture = new (track: MediaStreamTrack) => {
  takePhoto(settings?: { imageWidth?: number; imageHeight?: number }): Promise<Blob>;
  getPhotoCapabilities?(): Promise<{ imageWidth?: StepRange; imageHeight?: StepRange }>;
};

/** A photo and its size in pixels. */
export interface Shot {
  blob: Blob;
  width: number;
  height: number;
}

/**
 * The photo to keep: whichever has more pixels. A camera's still is not always its best
 * picture: on the Android emulator `takePhoto()` gave 176 x 144 while the video was 640 x 480.
 */
export function largerPhoto<T extends Shot>(still: T | null, frame: T | null): T | null {
  if (!still) return frame;
  if (!frame) return still;
  return still.width * still.height >= frame.width * frame.height ? still : frame;
}

interface StepRange extends Range {
  min?: number;
  step?: number;
}

/**
 * The still's size to ask for: the camera's largest, brought down to `UPLOAD_SIDE` on its long
 * side (a 50 MP still is decoded at ~200 MB and then shrunk for the upload anyway), on the
 * camera's own step. None when the camera does not say its sizes.
 */
export function stillSize(
  width: StepRange | undefined,
  height: StepRange | undefined,
  maxSide = UPLOAD_SIDE,
): { imageWidth: number; imageHeight: number } | undefined {
  if (!width?.max || !height?.max) return undefined;
  const scale = Math.min(1, maxSide / Math.max(width.max, height.max));
  const on = (v: number, r: StepRange) => {
    const step = r.step && r.step > 0 ? r.step : 1;
    const min = r.min ?? 1;
    return Math.max(min, Math.min(r.max as number, min + Math.floor((v - min) / step) * step));
  };
  return { imageWidth: on(width.max * scale, width), imageHeight: on(height.max * scale, height) };
}

/** A still's size in pixels: from its JPEG header, else by decoding it. */
async function stillPixels(blob: Blob): Promise<{ width: number; height: number }> {
  const size = await imageSize(blob);
  if (size) return size;
  const bitmap = await createImageBitmap(blob, { imageOrientation: "from-image" });
  const measured = { width: bitmap.width, height: bitmap.height };
  bitmap.close();
  return measured;
}

/** The camera's own still, asked for at its largest size up to `UPLOAD_SIDE`; null where the browser has none. */
async function takeStill(track: MediaStreamTrack): Promise<Shot | null> {
  const Still = (window as unknown as { ImageCapture?: StillCapture }).ImageCapture;
  if (!Still) return null;
  try {
    const camera = new Still(track);
    const caps = await camera.getPhotoCapabilities?.().catch(() => undefined);
    const wanted = stillSize(caps?.imageWidth, caps?.imageHeight);
    let blob: Blob;
    try {
      blob = await camera.takePhoto(wanted);
    } catch (e) {
      if (!wanted) throw e;
      blob = await camera.takePhoto(); // a size the camera will not take: its own choice rather than no still
    }
    return { blob, ...(await stillPixels(blob)) };
  } catch {
    return null;
  }
}

/** The frame the video shows now, as a JPEG. */
async function grabFrame(video: HTMLVideoElement): Promise<Shot | null> {
  if (!video.videoWidth) return null;
  const canvas = document.createElement("canvas");
  canvas.width = video.videoWidth;
  canvas.height = video.videoHeight;
  canvas.getContext("2d")?.drawImage(video, 0, 0);
  const blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/jpeg", 0.95));
  return blob ? { blob, width: canvas.width, height: canvas.height } : null;
}

export function useCamera(active: boolean) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const stream = useRef<MediaStream | null>(null);
  const [state, setState] = useState<CameraState>("starting");

  useEffect(() => {
    if (!active) return;
    // a browser gives the camera only to https and to localhost
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      setState("unavailable");
      return;
    }
    let gone = false;
    const stop = () => {
      stream.current?.getTracks().forEach((t) => t.stop()); // the camera's light goes out
      stream.current = null;
    };
    const start = () => {
      setState("starting");
      navigator.mediaDevices
        .getUserMedia({
          audio: false,
          video: { facingMode: { ideal: "environment" }, width: { ideal: 3840 }, height: { ideal: 2160 } },
        })
        .then((s) => {
          if (gone) {
            s.getTracks().forEach((t) => t.stop());
            return;
          }
          stream.current = s;
          if (videoRef.current) {
            videoRef.current.srcObject = s;
            void videoRef.current.play().catch(() => {});
          }
          setState("live");
        })
        .catch((e: DOMException) => {
          if (!gone) setState(e?.name === "NotAllowedError" ? "denied" : "unavailable");
        });
    };
    // Back from another app: iOS may have ended the camera (the picture stays black), or paused it.
    const back = () => {
      if (document.visibilityState !== "visible" || gone) return;
      const track = stream.current?.getVideoTracks()[0];
      if (!track || track.readyState === "ended") {
        if (stream.current) {
          stop();
          start();
        }
        return;
      }
      void videoRef.current?.play().catch(() => {});
    };
    start();
    document.addEventListener("visibilitychange", back);
    return () => {
      gone = true;
      document.removeEventListener("visibilitychange", back);
      stop();
    };
  }, [active]);

  /** The photo: the camera's own still or the frame on screen, whichever has more pixels. */
  const capture = useCallback(async (): Promise<File> => {
    const track = stream.current?.getVideoTracks()[0];
    const video = videoRef.current;
    if (!track || !video) throw new Error("The camera is not ready.");
    const frame = await grabFrame(video); // first: the still may pause the video
    const shot = largerPhoto(await takeStill(track), frame);
    if (!shot) throw new Error("The photo could not be taken.");
    return new File([shot.blob], `tile-${Date.now()}.jpg`, { type: "image/jpeg" });
  }, []);

  return { videoRef, state, capture };
}
