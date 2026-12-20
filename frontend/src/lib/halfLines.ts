/**
 * The two middles of a surface: half-way along it and half-way up it, measured on the surface
 * itself (its quad's plane) over the part of it that is seen. The split editor's guides.
 */
import type { Pt } from "../api";
import { apply, invert, rectToQuad } from "./homography";
import type { SplitLine } from "./partition";

/** About how many points of the picture are looked at to find the surface's ends. */
const SAMPLES = 250_000;
/** A piece of the mask smaller than this share of it is a stray speck: it has no say in the middle. */
const SPECK = 0.01;
/** Points closer to the plane's horizon than this (against the quad's middle) say nothing: a pixel
 *  there is metres of it. */
const HORIZON = 0.02;

/** The guides, each from one end of the surface to the other: the up-down one (constant u), then the
 *  one across (constant v). One that cannot be placed is left out. `mask`: the surface's alpha,
 *  row-major. */
export function halfLines(
  mask: ArrayLike<number>, width: number, height: number, quad: Pt[], widthMm: number, heightMm: number,
): SplitLine[] {
  if (quad.length !== 4) return [];
  const toPhoto = rectToQuad(widthMm, heightMm, quad);
  const toPlane = invert(toPhoto);
  if (!toPlane.every(Number.isFinite)) return [];
  // how far before the horizon a photo point is: positive in front of it
  const before = ([x, y]: Pt) => toPlane[6] * x + toPlane[7] * y + toPlane[8];
  const centre = before(apply(toPhoto, [widthMm / 2, heightMm / 2]));

  let [u0, u1, v0, v1] = [Infinity, -Infinity, Infinity, -Infinity];
  for (const p of seen(mask, width, height)) {
    if (before(p) / centre < HORIZON) continue;
    const [u, v] = apply(toPlane, p);
    u0 = Math.min(u0, u);
    u1 = Math.max(u1, u);
    v0 = Math.min(v0, v);
    v1 = Math.max(v1, v);
  }
  if (!(u1 > u0 && v1 > v0)) return [];

  const [u, v] = [(u0 + u1) / 2, (v0 + v1) / 2];
  const ends: [Pt, Pt][] = [[[u, v0], [u, v1]], [[u0, v], [u1, v]]];
  return ends.flatMap(([a, b]): SplitLine[] => {
    const [p, q] = [apply(toPhoto, a), apply(toPhoto, b)];
    const good = (e: Pt) => e.every(Number.isFinite) && before(e) / centre > 0;
    return good(p) && good(q) && Math.hypot(q[0] - p[0], q[1] - p[1]) >= 1 ? [[...p, ...q]] : [];
  });
}

/** Points all over the surface (a grid), without the specks. */
function seen(mask: ArrayLike<number>, width: number, height: number): Pt[] {
  const step = Math.max(1, Math.round(Math.sqrt((width * height) / SAMPLES)));
  const [w, h] = [Math.ceil(width / step), Math.ceil(height / step)];
  const point = (i: number): Pt => [
    Math.min(width - 0.5, ((i % w) + 0.5) * step),
    Math.min(height - 0.5, (Math.floor(i / w) + 0.5) * step),
  ];
  const left = new Uint8Array(w * h);
  let total = 0;
  for (let i = 0; i < left.length; i++) {
    const [x, y] = point(i);
    if (mask[Math.floor(y) * width + Math.floor(x)] >= 128) {
      left[i] = 1;
      total++;
    }
  }
  const out: Pt[] = [];
  for (let first = 0; first < left.length; first++) {
    if (!left[first]) continue;
    const piece = [first];
    left[first] = 0;
    const add = (j: number) => {
      if (!left[j]) return;
      left[j] = 0;
      piece.push(j);
    };
    for (let k = 0; k < piece.length; k++) {
      const i = piece[k];
      if (i % w > 0) add(i - 1);
      if (i % w < w - 1) add(i + 1);
      if (i >= w) add(i - w);
      if (i + w < left.length) add(i + w);
    }
    if (piece.length >= SPECK * total) for (const i of piece) out.push(point(i));
  }
  return out;
}

/** A guide as it is drawn: its stretches on the surface, and between them the ones where something
 *  stands in front of it or a window is cut in it. */
export function guideDots(
  line: SplitLine, mask: ArrayLike<number>, width: number, height: number,
): { from: Pt; to: Pt; hidden: boolean }[] {
  const out: { from: Pt; to: Pt; hidden: boolean }[] = [];
  const add = (from: Pt, to: Pt, hidden: boolean) => {
    if (Math.hypot(to[0] - from[0], to[1] - from[1]) >= 2) out.push({ from, to, hidden });
  };
  let at: Pt = [line[0], line[1]];
  for (const [a, b] of runsOnMask(line, mask, width, height)) {
    add(at, a, true);
    add(a, b, false);
    at = b;
  }
  add(at, [line[2], line[3]], true);
  return out;
}

/** The stretches of a line that lie on the surface. */
export function runsOnMask(line: SplitLine, mask: ArrayLike<number>, width: number, height: number): [Pt, Pt][] {
  const [x1, y1, x2, y2] = line;
  const n = Math.ceil(Math.hypot(x2 - x1, y2 - y1));
  const runs: [Pt, Pt][] = [];
  let from: Pt | null = null;
  let last: Pt | null = null;
  for (let k = 0; k <= n; k++) {
    const t = n ? k / n : 0;
    const p: Pt = [x1 + (x2 - x1) * t, y1 + (y2 - y1) * t];
    const [x, y] = [Math.min(width - 1, Math.max(0, Math.floor(p[0]))), Math.min(height - 1, Math.max(0, Math.floor(p[1])))];
    if (mask[y * width + x] >= 128) {
      from ??= p;
      last = p;
    } else if (from && last) {
      runs.push([from, last]);
      from = null;
    }
  }
  if (from && last) runs.push([from, last]);
  return runs;
}

/** A line nearly along a guide (within `maxDeg`) with its middle within `tolPx` of it, laid onto
 *  it; any other line as it is. Never from further than a twelfth of the surface's size across the
 *  guide (the other guide's length): a line drawn at a third of a narrow wall is a third. */
export function snapToHalf(line: SplitLine, halves: SplitLine[], tolPx: number, maxDeg = 6): SplitLine {
  const [x1, y1, x2, y2] = line;
  const len = Math.hypot(x2 - x1, y2 - y1);
  if (len < 1) return line;
  let best: { off: number; onto: (p: Pt) => Pt } | null = null;
  for (const [i, [ax, ay, bx, by]] of halves.entries()) {
    const other = halves[1 - i];
    const near = other ? Math.min(tolPx, Math.hypot(other[2] - other[0], other[3] - other[1]) / 12) : tolPx;
    const n = Math.hypot(bx - ax, by - ay);
    if (!(n > 0)) continue;
    const [dx, dy] = [(bx - ax) / n, (by - ay) / n];
    const turned = Math.abs(dx * (y2 - y1) - dy * (x2 - x1)) / len; // the sine of the angle between them
    const off = Math.abs(dx * ((y1 + y2) / 2 - ay) - dy * ((x1 + x2) / 2 - ax));
    if (turned > Math.sin((maxDeg * Math.PI) / 180) || off > near || (best && best.off <= off)) continue;
    best = {
      off,
      onto: ([x, y]) => {
        const t = (x - ax) * dx + (y - ay) * dy;
        return [ax + t * dx, ay + t * dy];
      },
    };
  }
  if (!best) return line;
  return [...best.onto([x1, y1]), ...best.onto([x2, y2])].map((v) => Math.round(v * 10) / 10) as SplitLine;
}
