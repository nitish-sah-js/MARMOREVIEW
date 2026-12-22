/** The room's surface map (`lib/surfaceMap.ts`), from the server's map of the room as it is drawn. */
import { useEffect, useState } from "react";

import type { Room } from "../api";
import { buildSurfaceMap, masksOfSeen, piecesOf, type Piece, type SurfaceMap } from "../lib/surfaceMap";

/** The scan's own masks are shrunk to this (px, the long side): enough for a line around a wall. */
const LONG_SIDE = 900;
/** The map is asked for this long after the scan's version last moved. */
const ASK_AFTER_MS = 120;

/** A phone has nothing to hover with: it is spared the map. */
function canHover(): boolean {
  return typeof window.matchMedia !== "function" || window.matchMedia("(any-hover: hover)").matches;
}

/** A grey picture's pixels (0-255), drawn at `width` x `height` (its own size when left out); null when it cannot be read. */
export function loadGrey(url: string, width?: number, height?: number): Promise<{ grey: Uint8Array; width: number; height: number } | null> {
  return new Promise((done) => {
    const img = new Image();
    img.onerror = () => done(null);
    img.onload = () => {
      const [w, h] = [width ?? img.naturalWidth, height ?? img.naturalHeight];
      if (!img.naturalWidth || !w || !h) return done(null);
      const canvas = document.createElement("canvas");
      canvas.width = w;
      canvas.height = h;
      const ctx = canvas.getContext("2d", { willReadFrequently: true });
      if (!ctx) return done(null);
      ctx.drawImage(img, 0, 0, w, h);
      const { data } = ctx.getImageData(0, 0, w, h);
      done({ grey: Uint8Array.from({ length: w * h }, (_, i) => data[i * 4]), width: w, height: h });
    };
    img.src = url;
  });
}

/** The room as it is drawn (`GET /api/rooms/{id}/surface-map`). Read at its own size: its values are surfaces,
 *  not shades, and a browser that shrinks it mixes them. */
async function drawnMap(room: Room, pieces: Piece[], version: number): Promise<SurfaceMap | null> {
  const got = await loadGrey(`/api/rooms/${room.id}/surface-map?v=${version}`);
  if (!got) return null;
  return buildSurfaceMap(pieces, masksOfSeen(got.grey, room.scan.surfaces.map((s) => s.id)), got.width, got.height);
}

/** The scan's own masks, one per surface: what the map is made of when the server cannot draw the room
 *  (its outlines are the scan's, not the tile's straightened ones). A mask that fails leaves its surface out. */
async function scannedMap(room: Room, pieces: Piece[], version: number): Promise<SurfaceMap | null> {
  const scale = Math.min(1, LONG_SIDE / Math.max(room.width, room.height));
  const [w, h] = [Math.max(1, Math.round(room.width * scale)), Math.max(1, Math.round(room.height * scale))];
  const ids = pieces.flatMap((p) => p.surfaceIds);
  const masks = await Promise.all(ids.map((id) => loadGrey(`/files/scans/${room.id}/${id}.png?v=${version}`, w, h)));
  if (masks.every((m) => !m)) return null;
  return buildSurfaceMap(pieces, new Map(ids.flatMap((id, i) => (masks[i] ? [[id, masks[i]!.grey] as const] : []))), w, h);
}

/** Read again whenever the scan changes (`version`). Null until the map is there, and while `enabled` is
 *  false. The map is the room as the room view draws it (every wall's outline straightened, as its tile's
 *  edge is): made from the scan's own masks, the line around a wall was not the edge of its tile. */
export function useSurfaceMap(room: Room | null, version: number, enabled: boolean): SurfaceMap | null {
  const [map, setMap] = useState<SurfaceMap | null>(null);
  useEffect(() => {
    setMap(null);
    if (!room || !enabled || !canHover()) return;
    const pieces = piecesOf(room.scan.surfaces);
    if (!pieces.length) return;
    let live = true;
    // asked a moment later: `version` moves once right after a room opens, and the server draws the room for each ask
    const wait = window.setTimeout(() => {
      void drawnMap(room, pieces, version)
        .then((drawn) => drawn ?? (live ? scannedMap(room, pieces, version) : null))
        .then((found) => {
          if (live && found) setMap(found);
        });
    }, ASK_AFTER_MS);
    return () => {
      live = false;
      window.clearTimeout(wait);
    };
  }, [room?.id, version, enabled]); // eslint-disable-line react-hooks/exhaustive-deps -- `version` stands for the scan
  return map;
}
