/** Partitions of a surface: mirrors backend/app/pipeline/partition.py (change both together).
 *
 * A line [x1, y1, x2, y2] (image px) cuts across the whole surface. A part is named by
 * which side of each line it lies on: one character per line, in order, "+" where
 * dx * (y - y1) - dy * (x - x1) >= 0, else "-". */

import type { Pt } from "../api";
import { apply, invert, rectToQuad } from "./homography";

export type SplitLine = [number, number, number, number];

export function keyAt(lines: SplitLine[], x: number, y: number): string {
  let key = "";
  for (const [x1, y1, x2, y2] of lines) key += (x2 - x1) * (y - y1) - (y2 - y1) * (x - x1) >= 0 ? "+" : "-";
  return key;
}

/** Most lines a surface takes (backend `partition.MAX_LINES`). */
export const MAX_LINES = 12;

/** `next` with its ends swapped if it points against `prev`: a moved line keeps its
 * direction, so its "+" side (and the part tiles keyed by it) stays on the same side. */
export function keepSense(prev: SplitLine, next: SplitLine): SplitLine {
  const dot = (prev[2] - prev[0]) * (next[2] - next[0]) + (prev[3] - prev[1]) * (next[3] - next[1]);
  return dot < 0 ? [next[2], next[3], next[0], next[1]] : next;
}

/** Part tiles after adding a line: both halves of a part keep its tile. */
export function partsAfterAdd(parts: Record<string, string | null>): Record<string, string | null> {
  const out: Record<string, string | null> = {};
  for (const [k, v] of Object.entries(parts)) {
    out[k + "+"] = v;
    out[k + "-"] = v;
  }
  return out;
}

/** Part tiles after removing line `i`: the two parts it separated merge. Same tile on
 * both: kept; different tiles (a part not listed has the main tile): the main tile. */
export function partsAfterRemove(parts: Record<string, string | null>, i: number): Record<string, string | null> {
  const MAIN = "\u0000main";
  const halves = new Map<string, Set<string | null>>();
  for (const k of Object.keys(parts)) {
    const nk = k.slice(0, i) + k.slice(i + 1);
    if (halves.has(nk)) continue;
    const vals = new Set<string | null>();
    for (const side of ["+", "-"]) {
      const ok = k.slice(0, i) + side + k.slice(i + 1);
      vals.add(ok in parts ? parts[ok] : MAIN);
    }
    halves.set(nk, vals);
  }
  const out: Record<string, string | null> = {};
  for (const [nk, vals] of halves) {
    if (vals.size !== 1) continue; // different tiles: back to the main tile
    const [v] = [...vals];
    if (v !== MAIN) out[nk] = v;
  }
  return out;
}

/** The line snapped to the surface's own directions when it is within `maxDeg` of one:
 * the plane's u (horizontal on a wall, a tile row on a floor) or v (vertical on a wall)
 * through the line's middle, from the surface's quad (`rectToQuad`). A straight line on
 * the plane is a straight line in the photo, so the snapped line is exact. */
export function snapLine(line: SplitLine, quad: Pt[], widthMm: number, heightMm: number, maxDeg = 6): SplitLine {
  const [x1, y1, x2, y2] = line;
  const len = Math.hypot(x2 - x1, y2 - y1);
  if (len < 1 || quad.length !== 4) return line;
  const H = rectToQuad(widthMm, heightMm, quad);
  const Hi = invert(H);
  const mid: Pt = [(x1 + x2) / 2, (y1 + y2) / 2];
  const [u0, v0] = apply(Hi, mid);
  const step = Math.max(widthMm, heightMm) * 0.05;
  const drawn = Math.atan2(y2 - y1, x2 - x1);
  let best: { diff: number; dx: number; dy: number } | null = null;
  for (const [du, dv] of [[step, 0], [0, step]]) {
    const a = apply(H, [u0 - du, v0 - dv]);
    const b = apply(H, [u0 + du, v0 + dv]);
    const dx = b[0] - a[0];
    const dy = b[1] - a[1];
    const n = Math.hypot(dx, dy);
    if (!(n > 1e-6) || !isFinite(n)) continue;
    let diff = Math.abs(Math.atan2(dy, dx) - drawn) % Math.PI;
    diff = Math.min(diff, Math.PI - diff);
    if (!best || diff < best.diff) best = { diff, dx: dx / n, dy: dy / n };
  }
  if (!best || best.diff > (maxDeg * Math.PI) / 180) return line;
  // keep the drawn direction's sense and length, through the middle
  const sense = best.dx * (x2 - x1) + best.dy * (y2 - y1) >= 0 ? 1 : -1;
  const hx = (best.dx * sense * len) / 2;
  const hy = (best.dy * sense * len) / 2;
  return [mid[0] - hx, mid[1] - hy, mid[0] + hx, mid[1] + hy].map((v) => Math.round(v * 10) / 10) as SplitLine;
}

export interface PartInfo {
  key: string;
  /** 1-based, ordered top-left to bottom-right by centre */
  number: number;
  cx: number;
  cy: number;
  pixels: number;
}

/** Per pixel, the index into `parts` (or -1 outside the surface), and the parts the
 * surface reaches. `mask`: the surface's alpha (0..255), row-major, width x height.
 *
 * The part of a pixel depends on which side of each line it is, and that only
 * changes where a line crosses the pixel's row. So the row is cut into runs at
 * the crossings and each run has one part for all its pixels: the work is one
 * pass over the surface's pixels, not one per line. */
export function partMap(
  mask: Uint8ClampedArray | Uint8Array,
  width: number,
  height: number,
  lines: SplitLine[],
): { index: Int16Array; parts: PartInfo[] } {
  const index = new Int16Array(width * height).fill(-1);
  const coef = lines.map(([x1, y1, x2, y2]) => [x2 - x1, y2 - y1, x1, y1] as const);
  const sums = new Map<number, { sx: number; sy: number; n: number }>();
  const runs: { rowBase: number; xa: number; xb: number; code: number }[] = [];

  for (let y = 0; y < height; y++) {
    const rowBase = y * width;
    // The row is cut where a line's side changes. The boundary is a whole pixel:
    // for a line whose side falls with x ("+") it is just after the crossing,
    // for one whose side rises it is at the crossing (the pixel on the line
    // itself is on the "+" side).
    const cuts: number[] = [0, width];
    for (const [dx, dy, x1, y1] of coef) {
      if (dy === 0) continue; // the line runs along the row: its side is fixed
      const xc = x1 + (dx * (y - y1)) / dy;
      const b = dy > 0 ? Math.floor(xc) + 1 : Math.ceil(xc);
      if (b > 0 && b < width) cuts.push(b);
    }
    cuts.sort((a, b) => a - b);
    for (let c = 0; c + 1 < cuts.length; c++) {
      const xa = cuts[c];
      const xb = cuts[c + 1];
      if (xb <= xa) continue;
      const mid = Math.floor((xa + xb) / 2); // the side is the same in the whole run
      let code = 0;
      for (let k = 0; k < coef.length; k++) {
        const [dx, dy, x1, y1] = coef[k];
        if (dx * (y - y1) - dy * (mid - x1) >= 0) code |= 1 << k;
      }
      let n = 0;
      let sx = 0;
      for (let x = xa; x < xb; x++) {
        if (mask[rowBase + x] >= 128) {
          n++;
          sx += x;
        }
      }
      if (!n) continue; // no surface in this run: the part does not exist here
      const e = sums.get(code);
      if (e) {
        e.sx += sx;
        e.sy += y * n;
        e.n += n;
      } else {
        sums.set(code, { sx, sy: y * n, n });
      }
      runs.push({ rowBase, xa, xb, code });
    }
  }

  const parts: PartInfo[] = [...sums.entries()].map(([c, e]) => ({
    key: lines.map((_, k) => ((c >> k) & 1 ? "+" : "-")).join(""),
    number: 0,
    cx: e.sx / e.n,
    cy: e.sy / e.n,
    pixels: e.n,
  }));
  parts.sort((a, b) => a.cy + a.cx * 0.5 - (b.cy + b.cx * 0.5));
  parts.forEach((p, n) => (p.number = n + 1));
  const byCode = new Map<number, number>();
  for (const [c] of sums) {
    const key = lines.map((_, k) => ((c >> k) & 1 ? "+" : "-")).join("");
    byCode.set(c, parts.findIndex((p) => p.key === key));
  }
  for (const run of runs) {
    const idx = byCode.get(run.code);
    if (idx === undefined) continue;
    for (let x = run.xa; x < run.xb; x++) {
      const i = run.rowBase + x;
      if (mask[i] >= 128) index[i] = idx;
    }
  }
  return { index, parts };
}
