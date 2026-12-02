/** The camera's live outline: a small detector of the browser's own, and the corners' rules. */
import { describe, expect, it } from "vitest";

import type { Pt } from "../api";
import { aspectDisagrees, cornersValid, findOutline, isSteady, orderCorners, ratioText, WHOLE_PHOTO, type Corners } from "../lib/tileOutline";

const W = 160;
const H = 120;

/** A frame: a quad of one colour on a background of another (both may be made uneven). */
function frame(quad: Pt[], opts: { tile?: number; ground?: number; falloff?: number; noise?: number } = {}): Uint8ClampedArray {
  const { tile = 220, ground = 60, falloff = 0, noise = 0 } = opts;
  const inside = (x: number, y: number) =>
    quad.every(([ax, ay], i) => {
      const [bx, by] = quad[(i + 1) % 4];
      return (bx - ax) * (y - ay) - (by - ay) * (x - ax) >= 0;
    });
  const out = new Uint8ClampedArray(W * H * 4);
  let seed = 7;
  const rand = () => ((seed = (seed * 1103515245 + 12345) & 0x7fffffff) / 0x7fffffff - 0.5) * 2 * noise;
  for (let y = 0; y < H; y++)
    for (let x = 0; x < W; x++) {
      const v = (inside(x, y) ? tile : ground + (falloff * x) / W) + rand();
      out.set([v, v, v, 255], (y * W + x) * 4);
    }
  return out;
}

const QUAD: Pt[] = [[38, 26], [124, 20], [136, 92], [28, 98]];
const px = (c: Corners): Pt[] => c.map(([x, y]) => [x * W, y * H] as Pt);
const worst = (a: Pt[], b: Pt[]) => Math.max(...a.map(([x, y], i) => Math.hypot(x - b[i][0], y - b[i][1])));

describe("the live outline", () => {
  it("finds a pale tile on a dark table", () => {
    const found = findOutline(frame(QUAD), W, H);
    expect(found).not.toBeNull();
    expect(worst(px(found as Corners), QUAD)).toBeLessThan(3);
  });

  it("finds a dark tile on a pale floor", () => {
    const found = findOutline(frame(QUAD, { tile: 40, ground: 200 }), W, H);
    expect(worst(px(found as Corners), QUAD)).toBeLessThan(3);
  });

  it("is not thrown by uneven light or by sensor noise", () => {
    const found = findOutline(frame(QUAD, { falloff: 40, noise: 3 }), W, H);
    expect(found).not.toBeNull();
    expect(worst(px(found as Corners), QUAD)).toBeLessThan(4);
  });

  it("finds a tile turned on the table", () => {
    const turned: Pt[] = [[80, 14], [138, 56], [84, 106], [24, 62]];
    const found = findOutline(frame(turned), W, H);
    expect(found).not.toBeNull();
    // which corner is "top-left" of a diamond depends on the units it is ordered in, so
    // both sides are ordered in pixels before they are compared
    expect(worst(orderCorners(px(found as Corners)), orderCorners(turned))).toBeLessThan(4);
  });

  it("says nothing when there is nothing to outline", () => {
    expect(findOutline(frame(QUAD, { tile: 60, ground: 60 }), W, H)).toBeNull(); // one flat colour
    const filling: Pt[] = [[-5, -5], [165, -5], [165, 125], [-5, 125]];
    expect(findOutline(frame(filling), W, H)).toBeNull(); // the tile fills the frame
    const speck: Pt[] = [[76, 56], [84, 56], [84, 64], [76, 64]];
    expect(findOutline(frame(speck), W, H)).toBeNull(); // too small to be the tile
  });
});

describe("the corners' rules", () => {
  it("puts four points in the order tl, tr, br, bl", () => {
    expect(orderCorners([QUAD[2], QUAD[0], QUAD[3], QUAD[1]])).toEqual(QUAD);
  });

  it("takes a real quad and refuses a crossed or a flat one", () => {
    expect(cornersValid(WHOLE_PHOTO)).toBe(true);
    expect(cornersValid([[0.2, 0.2], [0.8, 0.8], [0.8, 0.2], [0.2, 0.8]])).toBe(false);
    expect(cornersValid([[0.2, 0.5], [0.8, 0.5], [0.8, 0.501], [0.2, 0.501]])).toBe(false);
  });

  it("calls the outline steady only when it has stopped moving", () => {
    const still: Corners = [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]];
    const moved: Corners = [[0.25, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]];
    expect(isSteady([still, still, still, still, still])).toBe(true);
    expect(isSteady([still, still, moved, still, still])).toBe(false);
    expect(isSteady([still, still, null, still, still])).toBe(false);
    expect(isSteady([still, still, still])).toBe(false); // not long enough yet
  });

  it("notices a size that is not the photo's shape", () => {
    expect(aspectDisagrees(2, 1200, 600)).toBe(false);
    expect(aspectDisagrees(2.2, 1200, 600)).toBe(false); // the photo's own is an estimate
    expect(aspectDisagrees(2, 600, 600)).toBe(true);
    expect(aspectDisagrees(2, 600, 1200)).toBe(true); // width and height swapped
  });

  it("writes a ratio the way a person says it", () => {
    expect(ratioText(2)).toBe("2 : 1");
    expect(ratioText(1.02)).toBe("1 : 1");
    expect(ratioText(0.667)).toBe("1 : 1.5");
  });
});
