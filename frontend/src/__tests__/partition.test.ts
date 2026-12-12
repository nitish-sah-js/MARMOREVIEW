/**
 * The parts a split surface is cut into.
 *
 * `partMap` works on runs (the part of a pixel only changes where a line
 * crosses its row), so it has to agree with the plain per-pixel rule - and it
 * has to stay fast: the split editor redraws the tint on every line the
 * customer moves, on a phone.
 */
import { describe, expect, it } from "vitest";

import { keyAt, partMap, type SplitLine } from "../lib/partition";

/** The plain rule: the part of a pixel is the side of every line it is on.
 * The pixel's own coordinates, like the backend's key_at. */
function referenceParts(mask: Uint8Array, width: number, height: number, lines: SplitLine[]) {
  const index = new Int16Array(width * height).fill(-1);
  const codes = new Map<string, number>();
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const i = y * width + x;
      if (mask[i] < 128) continue;
      const key = keyAt(lines, x, y);
      let n = codes.get(key);
      if (n === undefined) {
        n = codes.size;
        codes.set(key, n);
      }
      index[i] = n;
    }
  }
  return { index, keys: [...codes.keys()] };
}

const rectangle = (width: number, height: number, inset = 20): Uint8Array => {
  const mask = new Uint8Array(width * height);
  for (let y = inset; y < height - inset; y++) {
    for (let x = inset; x < width - inset; x++) mask[y * width + x] = 255;
  }
  return mask;
};

describe("partMap", () => {
  it("finds the same parts as the plain rule", () => {
    const width = 120;
    const height = 100;
    const mask = rectangle(width, height);
    const lines: SplitLine[] = [
      [40, -10, 55, 110],
      [-10, 30, 130, 45],
      [80, 0, 80, 100], // a vertical line
    ];
    const { index, parts } = partMap(mask, width, height, lines);
    const ref = referenceParts(mask, width, height, lines);
    expect(parts.length).toBe(ref.keys.length);
    // The index of a pixel: the same part as the plain rule gives it.
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++) {
        const i = y * width + x;
        if (mask[i] < 128) {
          expect(index[i]).toBe(-1);
          continue;
        }
        const key = keyAt(lines, x, y);
        const p = parts.find((q) => q.key === key);
        expect(index[i], `pixel ${x},${y}`).toBe(parts.indexOf(p!));
      }
    }
  });

  it("counts the surface's pixels in each part", () => {
    const width = 100;
    const height = 100;
    const mask = rectangle(width, height, 0); // the whole photo is surface
    const { parts } = partMap(mask, width, height, [[50, 0, 50, 100]]);
    expect(parts.length).toBe(2);
    expect(parts.reduce((n, p) => n + p.pixels, 0)).toBe(width * height);
    // The pixel the line runs through is on its "+" side (the rule is >= 0),
    // so the first part has one pixel more than the second.
    expect(parts[0].pixels).toBe(51 * height);
    expect(parts[1].pixels).toBe(49 * height);
  });

  it("has one part when there are no lines", () => {
    const width = 40;
    const height = 30;
    const { parts } = partMap(rectangle(width, height, 2), width, height, []);
    expect(parts.length).toBe(1);
    expect(parts[0].key).toBe("");
    expect(parts[0].pixels).toBe(36 * 26);
  });

  it("ignores the parts that are not on the surface", () => {
    const width = 60;
    const height = 60;
    const mask = new Uint8Array(width * height);
    for (let y = 0; y < 20; y++) for (let x = 0; x < 30; x++) mask[y * width + x] = 255;
    const { parts, index } = partMap(mask, width, height, [[100, -10, 100, 70]]);
    // The line is outside the surface: the surface is all on one side.
    expect(parts.length).toBe(1);
    expect(parts[0].pixels).toBe(30 * 20);
    expect(index[0]).toBe(0);
  });

  it("is fast enough for the split editor", () => {
    const width = 1600;
    const height = 1200;
    const mask = rectangle(width, height, 100);
    const lines: SplitLine[] = Array.from({ length: 12 }, (_, i) => [
      100 + i * 120,
      0,
      180 + i * 120,
      height,
    ] as SplitLine);
    const t0 = performance.now();
    const { parts } = partMap(mask, width, height, lines);
    const ms = performance.now() - t0;
    expect(parts.length).toBeGreaterThan(1);
    expect(ms).toBeLessThan(1500);
  });
});
