/**
 * The phone's back camera, live, and a photo taken with it.
 *
 * A browser opens the camera only on https or on the address localhost; anywhere else (a
 * phone on the PC's LAN address) the state is "unavailable" and the scanner offers the
 * photo chooser instead. The camera is released as soon as the scanner stops asking for it.
 */
import { useCallback, useEffect, useRef, useState } from "react";

export type CameraState = "starting" | "live" | "denied" | "unavailable";

interface Range {
  max?: number;
}
type StillCapture = new (track: MediaStreamTrack) => {
  takePhoto(settings?: { imageWidth?: number; imageHeight?: number }): Promise<Blob>;
  getPhotoCapabilities?(): Promise<{ imageWidth?: Range; imageHeight?: Range }>;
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

/** The camera's own still, asked for at its largest size; null where the browser has none. */
async function takeStill(track: MediaStreamTrack): Promise<Shot | null> {
  const Still = (window as unknown as { ImageCapture?: StillCapture }).ImageCapture;
  if (!Still) return null;
  try {
    const camera = new Still(track);
    const caps = await camera.getPhotoCapabilities?.().catch(() => undefined);
    const width = caps?.imageWidth?.max;
    const height = caps?.imageHeight?.max;
    const blob = await camera.takePhoto(width && height ? { imageWidth: width, imageHeight: height } : undefined);
    const bitmap = await createImageBitmap(blob, { imageOrientation: "from-image" });
    const shot = { blob, width: bitmap.width, height: bitmap.height };
    bitmap.close();
    return shot;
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
    return () => {
      gone = true;
      stream.current?.getTracks().forEach((t) => t.stop()); // the camera's light goes out
      stream.current = null;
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
