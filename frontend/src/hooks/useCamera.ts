/**
 * The phone's back camera, live, and a photo taken with it.
 *
 * A browser opens the camera only on https or on the address localhost; anywhere else (a
 * phone on the PC's LAN address) the state is "unavailable" and the scanner offers the
 * photo chooser instead. The camera is released as soon as the scanner stops asking for it.
 */
import { useCallback, useEffect, useRef, useState } from "react";

export type CameraState = "starting" | "live" | "denied" | "unavailable";

type StillCapture = new (track: MediaStreamTrack) => { takePhoto(): Promise<Blob> };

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

  /** The photo: the camera's own full-size still where the browser has one, else the frame on screen. */
  const capture = useCallback(async (): Promise<File> => {
    const track = stream.current?.getVideoTracks()[0];
    const video = videoRef.current;
    if (!track || !video) throw new Error("The camera is not ready.");
    let blob: Blob | null = null;
    const Still = (window as unknown as { ImageCapture?: StillCapture }).ImageCapture;
    if (Still) blob = await new Still(track).takePhoto().catch(() => null);
    if (!blob) {
      const canvas = document.createElement("canvas");
      canvas.width = video.videoWidth;
      canvas.height = video.videoHeight;
      canvas.getContext("2d")?.drawImage(video, 0, 0);
      blob = await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/jpeg", 0.95));
    }
    if (!blob) throw new Error("The photo could not be taken.");
    return new File([blob], `tile-${Date.now()}.jpg`, { type: "image/jpeg" });
  }, []);

  return { videoRef, state, capture };
}
