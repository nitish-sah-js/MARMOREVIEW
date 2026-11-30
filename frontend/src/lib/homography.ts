// Client-side twin of backend/app/pipeline/geometry.py: maps plane mm <-> image px
// so the tile grid can be previewed live while the user drags the quad.
import type { Layout, Pt } from "../api";

type Mat3 = number[]; // row-major 3x3

/** Homography mapping the rectangle [0,w]x[0,h] (mm) onto quad (tl, tr, br, bl). */
export function rectToQuad(w: number, h: number, quad: Pt[]): Mat3 {
  const src: Pt[] = [[0, 0], [w, 0], [w, h], [0, h]];
  const A: number[][] = [];
  quad.forEach(([u, v], i) => {
    const [x, y] = src[i];
    A.push([x, y, 1, 0, 0, 0, -u * x, -u * y, u]);
    A.push([0, 0, 0, x, y, 1, -v * x, -v * y, v]);
  });
  // Gaussian elimination with partial pivoting on the 8x9 augmented matrix.
  for (let c = 0; c < 8; c++) {
    let p = c;
    for (let r = c + 1; r < 8; r++) if (Math.abs(A[r][c]) > Math.abs(A[p][c])) p = r;
    [A[c], A[p]] = [A[p], A[c]];
    for (let r = 0; r < 8; r++) {
      if (r === c || A[c][c] === 0) continue;
      const k = A[r][c] / A[c][c];
      for (let j = c; j < 9; j++) A[r][j] -= k * A[c][j];
    }
  }
  return [...A.map((row, i) => row[8] / row[i]), 1];
}

export function apply(H: Mat3, [x, y]: Pt): Pt {
  const w = H[6] * x + H[7] * y + H[8];
  return [(H[0] * x + H[1] * y + H[2]) / w, (H[3] * x + H[4] * y + H[5]) / w];
}

/** Real width / height of the rectangle imaged as `quad` (see rectangle_aspect in geometry.py). */
export function rectangleAspect(quad: Pt[], f: number, imgW: number, imgH: number): number {
  const H = rectToQuad(1, 1, quad);
  const col = (j: number) => {
    const [x, y, z] = [H[j], H[3 + j], H[6 + j]];
    return Math.hypot((x - (imgW / 2) * z) / f, (y - (imgH / 2) * z) / f, z);
  };
  const n2 = col(1);
  return n2 < 1e-12 ? 1 : Math.min(20, Math.max(0.05, col(0) / n2));
}

export const MIN_QUAD_EDGE_PX = 8;
/**
 * The backend's `MIN_QUAD_CORNER_SIN_SHALLOW`: only a corner that is nearly
 * straight is degenerate. A worktop seen nearly edge-on is a legitimate thin
 * rectangle, so the browser must not reject a quad the server would render.
 */
export const MIN_QUAD_CORNER_SIN = Math.sin((4 * Math.PI) / 180); // corner angles 4..176 degrees

/** Convex, clockwise on screen (tl, tr, br, bl) and not a sliver; mirrors quad_is_valid in geometry.py. */
export function quadIsValid(q: Pt[]): boolean {
  for (let i = 0; i < 4; i++) {
    const [a, b, c] = [q[i], q[(i + 1) % 4], q[(i + 2) % 4]];
    const e1 = [b[0] - a[0], b[1] - a[1]];
    const e2 = [c[0] - b[0], c[1] - b[1]];
    const [l1, l2] = [Math.hypot(e1[0], e1[1]), Math.hypot(e2[0], e2[1])];
    if (l1 < MIN_QUAD_EDGE_PX) return false;
    if (e1[0] * e2[1] - e1[1] * e2[0] <= MIN_QUAD_CORNER_SIN * l1 * l2) return false;
  }
  return true;
}

/** Liang–Barsky: clip segment p→q to [0,w]x[0,h], or null if outside. */
function clip(p: Pt, q: Pt, w: number, h: number): [Pt, Pt] | null {
  let t0 = 0;
  let t1 = 1;
  const dx = q[0] - p[0];
  const dy = q[1] - p[1];
  const edges: [number, number][] = [[-dx, p[0]], [dx, w - p[0]], [-dy, p[1]], [dy, h - p[1]]];
  for (const [pp, qq] of edges) {
    if (pp === 0) {
      if (qq < 0) return null;
      continue;
    }
    const t = qq / pp;
    if (pp < 0) t0 = Math.max(t0, t);
    else t1 = Math.min(t1, t);
    if (t0 > t1) return null;
  }
  return [[p[0] + t0 * dx, p[1] + t0 * dy], [p[0] + t1 * dx, p[1] + t1 * dy]];
}

export interface GridSpec {
  quad: Pt[];
  widthMm: number; // real size of the quad
  heightMm: number;
  tileW: number; // slab size, mm
  tileH: number;
  layout: Layout;
  rotationDeg: number;
  // Only scan quads carry an offset (their installer grid origin); hand-made quads use 0, 0.
  offsetMm?: Pt; // plane (u, v) of the tile grid's origin, as render.py's offset_mm
}

/** Tile joints inside the quad as image-space segments, laid out exactly like texture.py / render.py.
 *
 * A continuous slab has no joints: the backend blends its edges into one seamless
 * sheet (texture.py's `make_seamless`), so the render shows none either. */
export function gridSegments(g: GridSpec, maxSegments = 600): [Pt, Pt][] {
  if (g.layout === "continuous") return [];
  return _segments(g, g.layout, maxSegments);
}

/** Where the slab's pattern repeats: a grid of the tile's size, always. It is the
 * guide the continuous layout has instead of joints (it has none). */
export function periodSegments(g: GridSpec, maxSegments = 600): [Pt, Pt][] {
  return _segments(g, "straight", maxSegments);
}

function _segments(g: GridSpec, layout: Layout, maxSegments: number): [Pt, Pt][] {
  const H = rectToQuad(g.widthMm, g.heightMm, g.quad);
  const a = (g.rotationDeg * Math.PI) / 180;
  const [ca, sa] = [Math.cos(a), Math.sin(a)];
  const [du, dv] = g.offsetMm ?? [0, 0];
  // texture (s, t) -> plane (u, v): inverse of render.py's offset, then rotation
  const toPlane = ([s, t]: Pt): Pt => [s * ca + t * sa + du, -s * sa + t * ca + dv];
  const corners: Pt[] = [[0, 0], [g.widthMm, 0], [g.widthMm, g.heightMm], [0, g.heightMm]];
  const st = corners.map(([u, v]) => [(u - du) * ca - (v - dv) * sa, (u - du) * sa + (v - dv) * ca]);
  const [s0, s1] = [Math.min(...st.map((p) => p[0])), Math.max(...st.map((p) => p[0]))];
  const [t0, t1] = [Math.min(...st.map((p) => p[1])), Math.max(...st.map((p) => p[1]))];
  const out: [Pt, Pt][] = [];
  const add = (p: Pt, q: Pt) => {
    const c = clip(toPlane(p), toPlane(q), g.widthMm, g.heightMm);
    if (c && out.length < maxSegments) out.push([apply(H, c[0]), apply(H, c[1])]);
  };
  const { tileW: tw, tileH: th } = g;
  if ((s1 - s0) / tw + (t1 - t0) / th > maxSegments) return out;
  for (let k = Math.floor(t0 / th); k * th <= t1; k++) add([s0, k * th], [s1, k * th]);
  if (layout === "staggered") {
    for (let k = Math.floor(t0 / th); k * th <= t1; k++) {
      const shift = ((k % 2) + 2) % 2 ? tw / 2 : 0;
      for (let j = Math.floor((s0 - shift) / tw); j * tw + shift <= s1; j++) {
        add([j * tw + shift, k * th], [j * tw + shift, (k + 1) * th]);
      }
    }
  } else {
    for (let j = Math.floor(s0 / tw); j * tw <= s1; j++) add([j * tw, t0], [j * tw, t1]);
  }
  return out;
}

/** Length in mm of an image segment lying on the plane of `quad`. */
export function planeDistance(quad: Pt[], widthMm: number, heightMm: number, p: Pt, q: Pt): number {
  const H = rectToQuad(widthMm, heightMm, quad);
  const Hinv = invert(H);
  const [a, b] = [apply(Hinv, p), apply(Hinv, q)];
  return Math.hypot(a[0] - b[0], a[1] - b[1]);
}

export function invert(m: Mat3): Mat3 {
  const [a, b, c, d, e, f, g, h, i] = m;
  const A = e * i - f * h;
  const B = -(d * i - f * g);
  const C = d * h - e * g;
  const det = a * A + b * B + c * C;
  return [
    A / det, -(b * i - c * h) / det, (b * f - c * e) / det,
    B / det, (a * i - c * g) / det, -(a * f - c * d) / det,
    C / det, -(a * h - b * g) / det, (a * e - b * d) / det,
  ];
}
