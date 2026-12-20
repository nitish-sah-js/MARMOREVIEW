/** The two middles of a surface, the guides of the split editor. */
import { describe, expect, it } from "vitest";

import type { Pt } from "../api";
import { guideDots, halfLines, runsOnMask, snapToHalf } from "../lib/halfLines";
import { apply, rectToQuad } from "../lib/homography";
import type { SplitLine } from "../lib/partition";

const W = 400;
const H = 300;

/** The mask of the plane rectangle [u0, u1] x [v0, v1] (mm) of a quad, seen in the photo. */
function maskOf(quad: Pt[], w: number, h: number, u0: number, v0: number, u1: number, v1: number): Uint8Array {
  const toPhoto = rectToQuad(w, h, quad);
  const corners = ([[u0, v0], [u1, v0], [u1, v1], [u0, v1]] as Pt[]).map((p) => apply(toPhoto, p));
  const m = new Uint8Array(W * H);
  for (let y = 0; y < H; y++) {
    for (let x = 0; x < W; x++) {
      const inside = corners.every(([ax, ay], k) => {
        const [bx, by] = corners[(k + 1) % 4];
        return (bx - ax) * (y + 0.5 - ay) - (by - ay) * (x + 0.5 - ax) >= 0;
      });
      if (inside) m[y * W + x] = 255;
    }
  }
  return m;
}
/** How far (px) a point is from a line. */
const off = ([x1, y1, x2, y2]: SplitLine, [x, y]: Pt) =>
  Math.abs((x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)) / Math.hypot(x2 - x1, y2 - y1);

const FLAT: Pt[] = [[100, 50], [300, 50], [300, 250], [100, 250]];
// a wall going away to the right: its far half is much narrower in the photo
const SLANTED: Pt[] = [[40, 20], [340, 110], [340, 190], [40, 280]];

describe("the middles of a surface", () => {
  it("are up-down and across through the middle of a wall seen straight on", () => {
    const [upright, across] = halfLines(maskOf(FLAT, 1000, 1000, 0, 0, 1000, 1000), W, H, FLAT, 1000, 1000);
    for (const p of [[200, 60], [200, 240]] as Pt[]) expect(off(upright, p)).toBeLessThan(1);
    for (const p of [[110, 150], [290, 150]] as Pt[]) expect(off(across, p)).toBeLessThan(1);
  });

  it("are the wall's own middles when it is seen at a slant, not the picture's", () => {
    const toPhoto = rectToQuad(3000, 2400, SLANTED);
    const [upright, across] = halfLines(maskOf(SLANTED, 3000, 2400, 0, 0, 3000, 2400), W, H, SLANTED, 3000, 2400);
    for (const p of [[1500, 100], [1500, 2300]] as Pt[]) expect(off(upright, apply(toPhoto, p))).toBeLessThan(2);
    for (const p of [[100, 1200], [2900, 1200]] as Pt[]) expect(off(across, apply(toPhoto, p))).toBeLessThan(2);
    expect(Math.abs(apply(toPhoto, [1500, 1200])[0] - 190)).toBeGreaterThan(20); // 190: half-way in the photo
  });

  it("are those of what is seen of the wall, wherever its saved quad lies", () => {
    const [upright, across] = halfLines(maskOf(FLAT, 1000, 1000, 500, 0, 1000, 600), W, H, FLAT, 1000, 1000);
    expect(off(upright, [250, 100])).toBeLessThan(1);
    expect(off(across, [250, 110])).toBeLessThan(1);
  });

  it("do not move for a few stray pixels, and do for a real second piece", () => {
    const stray = maskOf(FLAT, 1000, 1000, 0, 0, 500, 1000);
    for (let y = 100; y < 106; y++) stray.fill(255, y * W + 380, y * W + 386);
    expect(off(halfLines(stray, W, H, FLAT, 1000, 1000)[0], [150, 100])).toBeLessThan(1);
    const pieces = maskOf(FLAT, 1000, 1000, 0, 0, 300, 1000); // left of a pillar, and right of it
    maskOf(FLAT, 1000, 1000, 700, 0, 1000, 1000).forEach((v, i) => v && (pieces[i] = v));
    expect(off(halfLines(pieces, W, H, FLAT, 1000, 1000)[0], [200, 100])).toBeLessThan(1);
  });

  it("are never off to infinity on a surface seen nearly edge-on, and none where nothing is seen", () => {
    const thin: Pt[] = [[150, 140], [250, 140], [399, 160], [0, 160]]; // a floor whose horizon is in the photo
    const all = new Uint8Array(W * H).fill(255);
    for (const line of halfLines(all, W, H, thin, 4000, 9000)) {
      expect(line.every(Number.isFinite)).toBe(true);
      expect(runsOnMask(line, all, W, H).length).toBeGreaterThan(0);
    }
    expect(halfLines(new Uint8Array(W * H), W, H, FLAT, 1000, 1000)).toEqual([]);
    expect(halfLines(all, W, H, [], 1000, 1000)).toEqual([]);
  });
});

describe("where a guide is drawn", () => {
  it("is on the surface only, a window left out", () => {
    const m = maskOf(FLAT, 1000, 1000, 0, 0, 1000, 1000);
    for (let y = 120; y < 160; y++) m.fill(0, y * W + 150, y * W + 250);
    const runs = runsOnMask([200, 0, 200, 300], m, W, H);
    expect(runs.length).toBe(2);
    const ends = runs.flatMap(([a, b]) => [a[1], b[1]]);
    [50, 120, 160, 250].forEach((y, k) => expect(Math.abs(ends[k] - y)).toBeLessThanOrEqual(1.5));
  });
});

describe("a guide that something stands in front of", () => {
  it("runs from one end of the surface to the other, no further", () => {
    const [upright, across] = halfLines(maskOf(FLAT, 1000, 1000, 0, 0, 1000, 1000), W, H, FLAT, 1000, 1000);
    const near = (a: number[], b: number[]) => a.forEach((v, k) => expect(Math.abs(v - b[k])).toBeLessThan(2));
    near(upright, [200, 50, 200, 250]);
    near(across, [100, 150, 300, 150]);
  });

  it("is fainter where the surface is hidden, and still there when it is hidden all along", () => {
    const m = maskOf(FLAT, 1000, 1000, 0, 0, 1000, 1000);
    for (let y = 120; y < 160; y++) m.fill(0, y * W + 150, y * W + 250);
    expect(guideDots([200, 50, 200, 250], m, W, H).map((d) => d.hidden)).toEqual([false, true, false]);
    for (let y = 0; y < H; y++) m.fill(0, y * W + 180, y * W + 220); // a pillar over the whole middle
    expect(guideDots([200, 50, 200, 250], m, W, H)).toEqual([{ from: [200, 50], to: [200, 250], hidden: true }]);
  });
});

describe("a line drawn near a guide", () => {
  const halves: SplitLine[] = [[200, 0, 200, 300], [0, 150, 400, 150]];

  it("goes onto it, keeping its direction", () => {
    expect(snapToHalf([204, 60, 207, 240], halves, 12)).toEqual([200, 60, 200, 240]);
    expect(snapToHalf([290, 158, 110, 155], halves, 12)).toEqual([290, 150, 110, 150]);
  });

  it("may still be a third of a narrow surface, where a third is as near as that", () => {
    const narrow: SplitLine[] = [[30, 0, 30, 300], [0, 150, 60, 150]]; // 60 px wide: its third is 10 px off
    expect(snapToHalf([20, 60, 20, 240], narrow, 12)).toEqual([20, 60, 20, 240]);
    expect(snapToHalf([27, 60, 27, 240], narrow, 12)).toEqual([30, 60, 30, 240]);
  });

  it("stays where it was drawn when it is further away, or turned", () => {
    for (const line of [[220, 60, 222, 240], [180, 60, 220, 240], [110, 170, 290, 170]] as SplitLine[]) {
      expect(snapToHalf(line, halves, 12)).toBe(line);
    }
    expect(snapToHalf([204, 60, 204, 240], [], 12)).toEqual([204, 60, 204, 240]);
  });
});
