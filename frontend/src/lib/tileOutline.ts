/**
 * The tile's outline in the camera's picture, and the rules a tile's four corners follow.
 *
 * The outline is only a hint for the person holding the phone: the server finds the tile
 * again on the photo that is taken (`api/tilescan.py`). So it is small and dependency-free
 * (a border flood on a frame about 160 px wide, under 2 ms), not a vision library.
 */
import type { Corners, Pt } from "../api";
import { quadIsValid } from "./homography";

export type { Corners } from "../api";

/** The corners of the whole photo. */
export const WHOLE_PHOTO: Corners = [
  [0, 0],
  [1, 0],
  [1, 1],
  [0, 1],
];

/** A jump of this many levels between neighbours is an edge. */
const STEP = 12;
/** The tile covers at least this much of the frame. */
const MIN_AREA = 0.08;
/** The tile's pixels over its own quad's area. */
const MIN_FILL = 0.85;
/** How many frames in a row must agree before the outline is steady. */
const STEADY_FRAMES = 5;

/** Four points as top-left, top-right, bottom-right, bottom-left (clockwise on screen). */
export function orderCorners(points: Pt[]): Corners {
  const cx = points.reduce((s, p) => s + p[0], 0) / points.length;
  const cy = points.reduce((s, p) => s + p[1], 0) / points.length;
  // y runs down, so a growing angle goes clockwise on screen
  const sorted = [...points].sort((a, b) => Math.atan2(a[1] - cy, a[0] - cx) - Math.atan2(b[1] - cy, b[0] - cx));
  let first = 0;
  for (let i = 1; i < sorted.length; i++) if (sorted[i][0] + sorted[i][1] < sorted[first][0] + sorted[first][1]) first = i;
  return [0, 1, 2, 3].map((i) => sorted[(first + i) % 4]) as Corners;
}

/** Twice the signed area of a quad (positive when clockwise on screen). */
function area2(q: Pt[]): number {
  let s = 0;
  for (let i = 0; i < 4; i++) {
    const [a, b] = [q[i], q[(i + 1) % 4]];
    s += a[0] * b[1] - b[0] * a[1];
  }
  return s;
}

/** Whether four corners enclose a tile: convex, in order, not a sliver, at least 1 % of the photo. */
export function cornersValid(c: Corners): boolean {
  const scaled = c.map(([x, y]) => [x * 1000, y * 1000] as Pt);
  return quadIsValid(scaled) && area2(c) / 2 >= 0.01;
}

/**
 * The tile's outline in one camera frame (RGBA), or null.
 *
 * The background is what can be reached from the frame's border without crossing an
 * edge: a pixel joins from a neighbour when no channel differs by STEP or more. Joining
 * by the neighbour, not by one colour, is what lets a table lit unevenly be one
 * background. The tile is what was not reached, the piece under the frame's centre.
 */
export function findOutline(rgba: Uint8ClampedArray, w: number, h: number): Corners | null {
  const n = w * h;
  const ground = new Uint8Array(n);
  const queue = new Int32Array(n);
  let head = 0;
  let tail = 0;
  const push = (i: number) => {
    if (!ground[i]) {
      ground[i] = 1;
      queue[tail++] = i;
    }
  };
  for (let x = 0; x < w; x++) {
    push(x);
    push((h - 1) * w + x);
  }
  for (let y = 0; y < h; y++) {
    push(y * w);
    push(y * w + w - 1);
  }
  const near = (a: number, b: number) =>
    Math.abs(rgba[a * 4] - rgba[b * 4]) < STEP &&
    Math.abs(rgba[a * 4 + 1] - rgba[b * 4 + 1]) < STEP &&
    Math.abs(rgba[a * 4 + 2] - rgba[b * 4 + 2]) < STEP;
  while (head < tail) {
    const i = queue[head++];
    const x = i % w;
    if (x > 0 && !ground[i - 1] && near(i, i - 1)) push(i - 1);
    if (x < w - 1 && !ground[i + 1] && near(i, i + 1)) push(i + 1);
    if (i >= w && !ground[i - w] && near(i, i - w)) push(i - w);
    if (i < n - w && !ground[i + w] && near(i, i + w)) push(i + w);
  }

  const centre = (h >> 1) * w + (w >> 1);
  if (ground[centre]) return null;

  // the unreached piece under the centre, and its furthest pixel along eight directions
  const seen = new Uint8Array(n);
  head = 0;
  tail = 0;
  seen[centre] = 1;
  queue[tail++] = centre;
  const dirs: [number, number][] = [
    [1, 1], [1, -1], [-1, -1], [-1, 1], // the diagonals: an upright tile's corners
    [1, 0], [0, -1], [-1, 0], [0, 1], //   the axes: a tile turned near 45 degrees
  ];
  const best = dirs.map(() => -Infinity);
  const at: Pt[] = dirs.map(() => [0, 0]);
  let count = 0;
  let touches = 0; // which borders the piece reaches, as bits
  while (head < tail) {
    const i = queue[head++];
    const x = i % w;
    const y = (i - x) / w;
    count++;
    if (x === 0) touches |= 1;
    if (x === w - 1) touches |= 2;
    if (y === 0) touches |= 4;
    if (y === h - 1) touches |= 8;
    for (let d = 0; d < dirs.length; d++) {
      const v = dirs[d][0] * x + dirs[d][1] * y;
      if (v > best[d]) {
        best[d] = v;
        at[d] = [x, y];
      }
    }
    const visit = (j: number) => {
      if (!ground[j] && !seen[j]) {
        seen[j] = 1;
        queue[tail++] = j;
      }
    };
    if (x > 0) visit(i - 1);
    if (x < w - 1) visit(i + 1);
    if (y > 0) visit(i - w);
    if (y < h - 1) visit(i + w);
  }
  if (touches === 15 || count < MIN_AREA * n) return null;

  const upright: Pt[] = [at[2], at[1], at[0], at[3]];
  const turned: Pt[] = [at[5], at[4], at[7], at[6]];
  const quad = Math.abs(area2(upright)) >= Math.abs(area2(turned)) ? upright : turned;
  if (count < MIN_FILL * (Math.abs(area2(quad)) / 2)) return null;
  const corners = orderCorners(quad.map(([x, y]) => [x / w, y / h] as Pt));
  return cornersValid(corners) ? corners : null;
}

/** Whether the outline has stopped moving: the last frames all found it, within `tolerance`. */
export function isSteady(recent: (Corners | null)[], tolerance = 0.012): boolean {
  if (recent.length < STEADY_FRAMES) return false;
  const last = recent.slice(-STEADY_FRAMES);
  if (last.some((c) => c === null)) return false;
  const all = last as Corners[];
  for (let a = 0; a < all.length; a++)
    for (let b = a + 1; b < all.length; b++)
      for (let k = 0; k < 4; k++)
        if (Math.hypot(all[a][k][0] - all[b][k][0], all[a][k][1] - all[b][k][1]) > tolerance) return false;
  return true;
}

/** Whether the size typed is far from the shape the photo shows (more than 20 % apart). */
export function aspectDisagrees(photoAspect: number, widthMm: number, heightMm: number): boolean {
  return Math.abs(Math.log(photoAspect / (widthMm / heightMm))) > Math.log(1.2);
}

/** A ratio the way a person says it: "2 : 1", "1 : 1.5". */
export function ratioText(aspect: number): string {
  const r = aspect >= 1 ? aspect : 1 / aspect;
  const t = r.toFixed(1).replace(/\.0$/, "");
  return aspect >= 1 ? `${t} : 1` : `1 : ${t}`;
}
