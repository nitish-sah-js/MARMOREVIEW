/** The room's surface map (`lib/surfaceMap.ts`), from the masks the server keeps of its scan. */
import { useEffect, useState } from "react";

import type { Room } from "../api";
import { buildSurfaceMap, piecesOf, type SurfaceMap } from "../lib/surfaceMap";

/** The masks are shrunk to this (px, the long side): enough for a line around a wall. */
const LONG_SIDE = 900;

/** A phone has nothing to hover with: it is spared the masks. */
function canHover(): boolean {
  return typeof window.matchMedia !== "function" || window.matchMedia("(any-hover: hover)").matches;
}

/** One mask as coverage per pixel (0-255); null when it cannot be read. */
function loadMask(url: string, width: number, height: number): Promise<Uint8Array | null> {
  return new Promise((done) => {
    const img = new Image();
    img.onerror = () => done(null);
    img.onload = () => {
      if (!img.naturalWidth) return done(null);
      const canvas = document.createElement("canvas");
      canvas.width = width;
      canvas.height = height;
      const ctx = canvas.getContext("2d", { willReadFrequently: true });
      if (!ctx) return done(null);
      ctx.drawImage(img, 0, 0, width, height);
      const { data } = ctx.getImageData(0, 0, width, height);
      done(Uint8Array.from({ length: width * height }, (_, i) => data[i * 4]));
    };
    img.src = url;
  });
}

/** Read again whenever the scan changes (`version`, as in the masks' address). Null until the masks
 *  are there, and while `enabled` is false; a mask that fails leaves its surface out. */
export function useSurfaceMap(room: Room | null, version: number, enabled: boolean): SurfaceMap | null {
  const [map, setMap] = useState<SurfaceMap | null>(null);
  useEffect(() => {
    setMap(null);
    if (!room || !enabled || !canHover()) return;
    const pieces = piecesOf(room.scan.surfaces);
    if (!pieces.length) return;
    let live = true;
    const scale = Math.min(1, LONG_SIDE / Math.max(room.width, room.height));
    const [w, h] = [Math.max(1, Math.round(room.width * scale)), Math.max(1, Math.round(room.height * scale))];
    const ids = pieces.flatMap((p) => p.surfaceIds);
    void Promise.all(ids.map((id) => loadMask(`/files/scans/${room.id}/${id}.png?v=${version}`, w, h))).then((masks) => {
      if (!live || masks.every((m) => !m)) return;
      setMap(buildSurfaceMap(pieces, new Map(ids.flatMap((id, i) => (masks[i] ? [[id, masks[i]!] as const] : []))), w, h));
    });
    return () => {
      live = false;
    };
  }, [room?.id, version, enabled]); // eslint-disable-line react-hooks/exhaustive-deps -- `version` stands for the scan
  return map;
}
