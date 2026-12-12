/**
 * Parity between the browser's twins of the backend's maths.
 *
 * `homography.ts` re-implements `geometry.py` and `partition.ts` re-implements
 * `partition.py`. They used to be kept in step by hand, so they could drift
 * apart silently: the live grid preview would stop matching the render while
 * every test still passed.
 *
 * The expectations come from `backend/scripts/make_parity.py`, which computes
 * them with the backend's own functions (and reads the joint layout out of the
 * texture the backend builds). Rerun that script after changing any backend
 * maths; this test then points at what moved.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

import { apply, invert, quadIsValid, rectangleAspect, rectToQuad, MIN_QUAD_EDGE_PX, MIN_QUAD_CORNER_SIN } from "../lib/homography";
import { keyAt, partMap, type SplitLine } from "../lib/partition";
import { gridSegments } from "../lib/homography";
import { EDGE_PROFILES, profileShape } from "../lib/edgeProfiles";
import type { EdgeProfile } from "../api";

interface Parity {
  constants: { MIN_QUAD_EDGE_PX: number; MIN_QUAD_CORNER_SIN: number };
  quadIsValid: { quad: [number, number][]; expected: boolean }[];
  rectangleAspect: { quad: [number, number][]; focal_px: number; width: number; height: number; expected: number }[];
  rectToQuad: { quad: [number, number][]; width_mm: number; height_mm: number; expected: number[][] }[];
  keyAt: { lines: SplitLine[]; x: number; y: number; expected: string }[];
  partKeys: { lines: SplitLine[]; expected: string[] }[];
  gridJoints: {
    layout: "straight" | "staggered";
    tile_w_mm: number;
    tile_h_mm: number;
    vertical_row0_mm: number[];
    vertical_row1_mm: number[];
    horizontal_mm: number[];
  }[];
  edgeProfiles: { profile: EdgeProfile; thickness_mm: number; top: "arc" | "chamfer" | null; size: number; bottom: number }[];
}

const parity: Parity = JSON.parse(
  readFileSync(resolve(process.cwd(), "src/__fixtures__/parity.json"), "utf-8"),
);

/** The same quad as the backend, as a tuple list. */
const quad = (q: [number, number][]) => q.map(([x, y]) => [x, y] as [number, number]);

describe("parity with backend/app/pipeline/geometry.py", () => {
  it("uses the same constants", () => {
    expect(MIN_QUAD_EDGE_PX).toBe(parity.constants.MIN_QUAD_EDGE_PX);
    expect(MIN_QUAD_CORNER_SIN).toBeCloseTo(parity.constants.MIN_QUAD_CORNER_SIN, 12);
  });

  it("agrees on quad_is_valid", () => {
    for (const v of parity.quadIsValid) {
      expect(quadIsValid(quad(v.quad)), JSON.stringify(v.quad)).toBe(v.expected);
    }
  });

  it("agrees on rectangle_aspect", () => {
    for (const v of parity.rectangleAspect) {
      const got = rectangleAspect(quad(v.quad), v.focal_px, v.width, v.height);
      // The two do the same algebra differently (the backend inverts K with
      // numpy, the browser by hand), so they differ by float noise only.
      expect(Math.abs(got - v.expected)).toBeLessThan(1e-6 * Math.max(1, Math.abs(v.expected)));
    }
  });

  it("agrees on quad_homography", () => {
    for (const v of parity.rectToQuad) {
      const got = rectToQuad(v.width_mm, v.height_mm, quad(v.quad));
      const want = v.expected.flat();
      // The homography is defined up to a scale; compare it normalised. The
      // backend solves it in float32 (cv2.getPerspectiveTransform) and the
      // browser in float64, so they differ by float32 precision.
      const k = want[8] || 1;
      for (let i = 0; i < 9; i++) {
        const diff = Math.abs(got[i] - want[i] / k);
        expect(diff, `entry ${i}`).toBeLessThan(1e-4 * Math.max(1, Math.abs(want[i] / k)));
      }
    }
  });
});

describe("parity with backend/app/pipeline/partition.py", () => {
  it("agrees on key_at", () => {
    for (const v of parity.keyAt) {
      expect(keyAt(v.lines, v.x, v.y)).toBe(v.expected);
    }
  });

  it("finds the same parts of a split surface", () => {
    for (const v of parity.partKeys) {
      const size = 300;
      const mask = new Uint8Array(size * size);
      for (let y = 20; y < 280; y++) for (let x = 20; x < 280; x++) mask[y * size + x] = 255;
      const { parts } = partMap(mask, size, size, v.lines);
      expect(parts.map((p) => p.key).sort()).toEqual(v.expected);
    }
  });
});

describe("parity with the texture the backend builds", () => {
  /** The plane coordinates (mm) of an image point, through the inverse homography. */
  const toPlane = (p: [number, number], H: number[]) => apply(invert(H), p);

  it("puts the joints where the backend's texture has them", () => {
    for (const v of parity.gridJoints) {
      const { tile_w_mm: tw, tile_h_mm: th, layout } = v;
      const W = tw * 3;
      const H = th * 4;
      // 1 mm = 1 px, so the plane coordinates are the image coordinates.
      const q: [number, number][] = [
        [0, 0],
        [W, 0],
        [W, H],
        [0, H],
      ];
      const Hm = rectToQuad(W, H, q);
      const segs = gridSegments({ quad: q, widthMm: W, heightMm: H, tileW: tw, tileH: th, layout, rotationDeg: 0 });

      const vertical: { u: number; v0: number; v1: number }[] = [];
      const horizontal: number[] = [];
      for (const [p, r] of segs) {
        const a = toPlane(p, Hm);
        const b = toPlane(r, Hm);
        if (Math.abs(a[0] - b[0]) < 0.5) {
          vertical.push({ u: a[0], v0: Math.min(a[1], b[1]), v1: Math.max(a[1], b[1]) });
        } else if (Math.abs(a[1] - b[1]) < 0.5) {
          horizontal.push(a[1]);
        }
      }

      // The vertical joints of a row: a straight grid draws one line for the
      // whole surface, a staggered one a line per row (shifted by half a tile).
      const offsets = (row: number) => {
        const top = row * th;
        const bot = top + th;
        const set = new Set(
          vertical
            .filter((j) => j.v0 <= top + 1 && j.v1 >= bot - 1)
            .map((j) => Number((j.u % tw).toFixed(2))),
        );
        return [...set].sort((x, y) => x - y);
      };
      const near = (got: number[], want: number[], period: number) => {
        expect(got.length, `got ${got} want ${want}`).toBe(want.length);
        for (const w of want) {
          expect(got.some((g) => Math.abs(g - w) < 1 || Math.abs(g - w - period) < 1)).toBe(true);
        }
      };

      near(offsets(0), v.vertical_row0_mm, tw);
      near(offsets(1), v.vertical_row1_mm, tw);
      // The horizontal joints are one tile apart, starting at the first row.
      const hs = [...new Set(horizontal.map((y) => Number((y % th).toFixed(2))))].sort((x, y) => x - y);
      near(hs, v.horizontal_mm, th);
    }
  });

  it("draws no joints for a continuous slab (the backend's is seamless)", () => {
    const q: [number, number][] = [
      [0, 0],
      [1800, 0],
      [1800, 1200],
      [0, 1200],
    ];
    const segs = gridSegments({
      quad: q,
      widthMm: 1800,
      heightMm: 1200,
      tileW: 600,
      tileH: 600,
      layout: "continuous",
      rotationDeg: 0,
    });
    expect(segs).toEqual([]);
  });
});


describe("parity with backend/app/pipeline/slab_edge.py (the edge profiles)", () => {
  it("offers exactly the profiles the render draws", () => {
    const backend = [...new Set(parity.edgeProfiles.map((p) => p.profile))];
    expect(EDGE_PROFILES.map((p) => p.value)).toEqual(backend);
  });

  it("draws the same cross-section as the render", () => {
    for (const p of parity.edgeProfiles) {
      const got = profileShape(p.profile, p.thickness_mm);
      expect(got.top).toBe(p.top);
      expect(got.size).toBeCloseTo(p.size, 9);
      expect(got.bottom).toBeCloseTo(p.bottom, 9);
    }
  });
});
