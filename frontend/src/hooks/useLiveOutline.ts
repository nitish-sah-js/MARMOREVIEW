/**
 * The tile's outline in the live camera picture, about eight times a second.
 *
 * Each look draws the video onto a small canvas (160 px wide) and runs `findOutline` on
 * it. Nothing is sent anywhere: the outline only helps the seller frame the tile.
 */
import { type RefObject, useEffect, useRef, useState } from "react";

import { type Corners, findOutline, isSteady } from "../lib/tileOutline";

const WIDTH = 160;
const EVERY_MS = 120;

export function useLiveOutline(videoRef: RefObject<HTMLVideoElement>, active: boolean) {
  const [outline, setOutline] = useState<Corners | null>(null);
  const [steady, setSteady] = useState(false);
  const recent = useRef<(Corners | null)[]>([]);

  useEffect(() => {
    if (!active) return;
    const canvas = document.createElement("canvas");
    const ctx = canvas.getContext("2d", { willReadFrequently: true });
    if (!ctx) return;
    let frame = 0;
    let last = 0;
    const look = (now: number) => {
      frame = requestAnimationFrame(look);
      const video = videoRef.current;
      if (now - last < EVERY_MS || !video || video.readyState < 2 || !video.videoWidth) return;
      last = now;
      const h = Math.max(1, Math.round((WIDTH * video.videoHeight) / video.videoWidth));
      canvas.width = WIDTH;
      canvas.height = h;
      ctx.drawImage(video, 0, 0, WIDTH, h);
      const found = findOutline(ctx.getImageData(0, 0, WIDTH, h).data, WIDTH, h);
      recent.current = [...recent.current, found].slice(-5);
      setOutline(found);
      setSteady(isSteady(recent.current));
    };
    frame = requestAnimationFrame(look);
    return () => {
      cancelAnimationFrame(frame);
      recent.current = [];
    };
  }, [active, videoRef]);

  return { outline, steady };
}
