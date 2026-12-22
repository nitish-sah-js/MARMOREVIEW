/**
 * Which surface of the room is under a point of the picture, and how it is lit up: for telling
 * the seller which wall is "Wall 2". Built from the surfaces' stored masks, shrunk.
 */
import type { ScanSurface } from "../api";
import { surfaceTargets } from "./surfaceGroups";

/** One thing to name: a surface, or a clad object / a countertop with all its faces. */
export interface Piece {
  /** the id of its button (`surfaceGroups.ts`) */
  id: string;
  label: string;
  surfaceIds: string[];
}

export interface SurfaceMap {
  width: number;
  height: number;
  pieces: Piece[];
  /** per pixel the piece that is seen there, -1 for none */
  index: Int16Array;
  /** per pixel how deep inside its piece it lies, in thirds of a pixel */
  depth: Uint16Array;
  /** per piece where its name goes, as fractions of the picture; null when none of it is seen */
  spots: ([number, number] | null)[];
}

/** A countertop's front face is the countertop's ("counter-1-edge2" -> "counter-1"; the server's `top_id_of`). */
const EDGE_ID = /^(.+)-edge\d*$/;

/** The room's pieces in the order they are drawn, so that the last one at a point is the one seen:
 *  floor, walls, clad objects, countertops (`services/drawing.py`'s `render_key`). */
export function piecesOf(surfaces: ScanSurface[]): Piece[] {
  const walls = surfaces.filter((s) => s.kind === "wall");
  const drawn = [
    ...surfaces.filter((s) => s.kind === "floor"),
    ...walls.filter((s) => !s.group),
    ...walls.filter((s) => s.group),
    ...surfaces.filter((s) => s.kind === "countertop"),
  ];
  const edges = surfaces.filter((s) => s.kind === "counter_edge").map((s) => s.id);
  return surfaceTargets(drawn).map((t) => ({
    ...t,
    surfaceIds: [...t.surfaceIds, ...edges.filter((e) => t.surfaceIds.includes(EDGE_ID.exec(e)?.[1] ?? ""))],
  }));
}

/** A surface's value in the server's map: its place in the scan's list + 1, times this (the server's `drawing.MAP_STEP`). */
export const MAP_STEP = 8;

/** The server's map of the room as it is drawn (`GET /api/rooms/{id}/surface-map`: per pixel the surface seen
 *  there, 0 for none) as one mask per surface, for `buildSurfaceMap`. `ids`: the scan's surfaces, in the scan's order. */
export function masksOfSeen(seen: Uint8Array, ids: string[]): Map<string, Uint8Array> {
  const masks = ids.map(() => new Uint8Array(seen.length));
  for (let i = 0; i < seen.length; i++) {
    const k = Math.round(seen[i] / MAP_STEP) - 1;
    if (k >= 0 && k < ids.length) masks[k][i] = 255;
  }
  return new Map(ids.map((id, k) => [id, masks[k]] as const));
}

/** `masks`: per surface id how much of each pixel it covers (0-255), `width` x `height`. A surface
 *  without one is left out. */
export function buildSurfaceMap(pieces: Piece[], masks: Map<string, Uint8Array>, width: number, height: number): SurfaceMap {
  const index = new Int16Array(width * height).fill(-1);
  pieces.forEach((p, k) => {
    for (const id of p.surfaceIds) {
      const mask = masks.get(id);
      if (mask) for (let i = 0; i < index.length; i++) if (mask[i] >= 128) index[i] = k;
    }
  });
  const depth = depthInside(index, width, height);
  return { width, height, pieces, index, depth, spots: namePlaces(pieces.length, index, depth, width, height) };
}

/** The distance to the nearest pixel of something else, the picture's edge included (a 3-4 chamfer). */
function depthInside(index: Int16Array, w: number, h: number): Uint16Array {
  const d = new Uint16Array(w * h);
  const near = (i: number, x: number, y: number, dx: number, dy: number, step: number) => {
    const [nx, ny] = [x + dx, y + dy];
    if (nx < 0 || ny < 0 || nx >= w || ny >= h) return step;
    const j = ny * w + nx;
    return index[j] === index[i] ? d[j] + step : step;
  };
  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const i = y * w + x;
      if (index[i] < 0) continue;
      d[i] = Math.min(near(i, x, y, -1, 0, 3), near(i, x, y, 0, -1, 3), near(i, x, y, -1, -1, 4), near(i, x, y, 1, -1, 4));
    }
  }
  for (let y = h - 1; y >= 0; y--) {
    for (let x = w - 1; x >= 0; x--) {
      const i = y * w + x;
      if (index[i] < 0) continue;
      d[i] = Math.min(d[i], near(i, x, y, 1, 0, 3), near(i, x, y, 0, 1, 3), near(i, x, y, 1, 1, 4), near(i, x, y, -1, 1, 4));
    }
  }
  return d;
}

/** For each piece the point nearest its middle among those well inside it: the middle itself may be
 *  a window, or another wall. */
function namePlaces(count: number, index: Int16Array, depth: Uint16Array, w: number, h: number): ([number, number] | null)[] {
  const [n, sx, sy, deepest] = [0, 1, 2, 3].map(() => new Float64Array(count));
  for (let i = 0; i < index.length; i++) {
    const k = index[i];
    if (k < 0) continue;
    n[k]++;
    sx[k] += i % w;
    sy[k] += Math.floor(i / w);
    if (depth[i] > deepest[k]) deepest[k] = depth[i];
  }
  const best = new Float64Array(count).fill(Infinity);
  const spots: ([number, number] | null)[] = new Array(count).fill(null);
  for (let i = 0; i < index.length; i++) {
    const k = index[i];
    if (k < 0 || depth[i] < 0.7 * deepest[k]) continue;
    const [x, y] = [i % w, Math.floor(i / w)];
    const off = (x - sx[k] / n[k]) ** 2 + (y - sy[k] / n[k]) ** 2;
    if (off < best[k]) {
      best[k] = off;
      spots[k] = [(x + 0.5) / w, (y + 0.5) / h];
    }
  }
  return spots;
}

/** The piece at a point given as fractions of the picture; null where there is none. */
export function pieceAt(map: SurfaceMap, fx: number, fy: number): string | null {
  if (!(fx >= 0 && fx < 1 && fy >= 0 && fy < 1)) return null;
  const k = map.index[Math.floor(fy * map.height) * map.width + Math.floor(fx * map.width)];
  return k < 0 ? null : map.pieces[k].id;
}

// Seen on a white marble and on a black one: a blue tint, and a white line with a dark one inside it.
const TINT = [37, 110, 255, 70];
const LINE = [255, 255, 255, 235];
const LINE_INSIDE = [12, 26, 60, 170];

/** The highlight of some pieces as a picture (RGBA) of the map's size, clear everywhere else. */
export function highlightPixels(map: SurfaceMap, ids: string[]): Uint8ClampedArray {
  const px = new Uint8ClampedArray(map.width * map.height * 4);
  const lit = map.pieces.map((p) => ids.includes(p.id));
  for (let i = 0; i < map.index.length; i++) {
    const k = map.index[i];
    if (k < 0 || !lit[k]) continue;
    px.set(map.depth[i] <= 4 ? LINE : map.depth[i] <= 7 ? LINE_INSIDE : TINT, i * 4);
  }
  return px;
}
