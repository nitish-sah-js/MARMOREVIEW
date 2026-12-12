/**
 * The canvas is sized in image pixels and scaled by CSS, so the drawing code
 * needs to know how many image pixels a screen pixel is worth (to keep line
 * widths and handle radii constant on screen).
 *
 * The canvas can have no layout at all: it is inside a `hidden` container while
 * the shop page is shown, and a `display: none` element has no width. Dividing
 * by it gives Infinity, and `Infinity || 1` is still Infinity (it is truthy),
 * so the drawing silently stops.
 */
export function fitScale(imageWidth: number, rectWidth: number): number {
  return imageWidth / (rectWidth > 0 ? rectWidth : imageWidth);
}

/**
 * How the editor's canvas is zoomed inside its box: scaled by `z` about the box's top-left
 * corner, then moved by (`x`, `y`) CSS px. A point `p` of the box (unzoomed) shows at
 * (x + z * p[0], y + z * p[1]). The canvas's own rect already includes this, so mapping a
 * pointer to image px through `getBoundingClientRect` stays right at any zoom.
 */
export interface View {
  z: number;
  x: number;
  y: number;
}

export const IDENTITY_VIEW: View = { z: 1, x: 0, y: 0 };
export const MAX_ZOOM = 8;

type P = readonly [number, number];

/** The view kept inside its `w` x `h` box: zoom 1 to MAX_ZOOM, and never moved so far that
 *  the box shows past the canvas's edge. */
export function clampView(v: View, w: number, h: number): View {
  const z = Math.min(MAX_ZOOM, Math.max(1, Number.isFinite(v.z) ? v.z : 1));
  const x = Math.min(0, Math.max(w - z * w, Number.isFinite(v.x) ? v.x : 0));
  const y = Math.min(0, Math.max(h - z * h, Number.isFinite(v.y) ? v.y : 0));
  return { z, x, y };
}

/**
 * The view two fingers ask for. They were at `a0` and `b0` (box px) when the view was `start`
 * and are now at `a1` and `b1`: the zoom follows their spread, and the point that was under
 * their midpoint stays under it (so moving both fingers pans). Computed from the gesture's
 * start, not step by step, so it does not drift.
 */
export function pinchView(start: View, a0: P, b0: P, a1: P, b1: P, w: number, h: number): View {
  const d0 = Math.hypot(b0[0] - a0[0], b0[1] - a0[1]);
  const d1 = Math.hypot(b1[0] - a1[0], b1[1] - a1[1]);
  const ratio = d0 >= 1 && d1 >= 1 ? d1 / d0 : 1; // fingers on one spot: no zoom, only the pan
  const z = Math.min(MAX_ZOOM, Math.max(1, start.z * ratio));
  const m0 = [(a0[0] + b0[0]) / 2, (a0[1] + b0[1]) / 2];
  const m1 = [(a1[0] + b1[0]) / 2, (a1[1] + b1[1]) / 2];
  const lx = (m0[0] - start.x) / start.z; // the box point under the first midpoint
  const ly = (m0[1] - start.y) / start.z;
  return clampView({ z, x: m1[0] - z * lx, y: m1[1] - z * ly }, w, h);
}

export const isZoomed = (v: View) => v.z > 1.001;

/** The CSS transform of a view (none when it is not zoomed or moved). */
export function viewTransform(v: View): string | undefined {
  if (!isZoomed(v) && v.x === 0 && v.y === 0) return undefined;
  return `translate(${v.x}px, ${v.y}px) scale(${v.z})`;
}

/** A typed decimal ("0.8", ".8", "1,5"); null for an empty or unfinished one ("", ".", "1.2.3"). */
export function parseDecimal(text: string): number | null {
  const s = text.trim().replace(",", ".");
  if (!/^(\d+\.?\d*|\.\d+)$/.test(s)) return null;
  const v = Number(s);
  return Number.isFinite(v) ? v : null;
}
