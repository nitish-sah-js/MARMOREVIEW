import { describe, expect, it } from "vitest";

import type { LabelCheck } from "../api";
import { kindAt, MODEL_RGBA, OURS_RGBA, overlayPixels, pct, ratio, saidAt, type CheckMaps } from "../lib/labelCheck";

// a 4 x 2 picture: the model says wall on the top row, floor below; we tile wall on the left half
// of the top row and the floor on the whole bottom row, and the countertop in one top pixel the model called wall
const maps: CheckMaps = {
  width: 4,
  height: 2,
  codes: Uint8Array.from([2, 2, 2, 2, 1, 1, 1, 5]),
  ours: Uint8Array.from([2, 2, 0, 3, 1, 1, 1, 1]),
  classes: Uint8Array.from([0, 0, 0, 0, 3, 3, 3, 4]),
};
const check = {
  class_names: ["wall", "building", "sky", "floor", "cabinet, closet"],
  code_names: { "0": "other", "1": "floor", "2": "wall", "3": "ceiling", "4": "countertop", "5": "object" },
} as unknown as LabelCheck;

function at(px: Uint8ClampedArray, i: number) {
  return Array.from(px.slice(i * 4, i * 4 + 4));
}

describe("the model check", () => {
  it("the kind under the mouse is ours, else the model's", () => {
    expect(kindAt(maps, 0.1, 0.1)).toBe("wall");
    expect(kindAt(maps, 0.6, 0.1)).toBe("wall"); // ours has nothing there: the model's
    expect(kindAt(maps, 0.9, 0.1)).toBe("countertop"); // ours wins
    expect(kindAt(maps, 0.9, 0.9)).toBe("floor"); // the model's object, our floor
    expect(kindAt(maps, 1.2, 0.5)).toBeNull();
  });

  it("names what the model said there", () => {
    expect(saidAt(maps, check, 0.9, 0.9)).toEqual({ className: "cabinet", code: "object", ours: "floor" });
    expect(saidAt(maps, { ...check, class_names: null }, 0.1, 0.1)).toEqual({ className: null, code: "wall", ours: "wall" });
  });

  it("orange for the model only, blue for ours only, both where they agree, clear elsewhere", () => {
    const wall = overlayPixels(maps, "wall");
    expect(at(wall, 2)).toEqual([...MODEL_RGBA]); // the model's wall we left
    expect(at(wall, 3)).toEqual([...MODEL_RGBA]); // the model's wall we tiled as countertop
    expect([at(wall, 0), at(wall, 1)].every((p) => [MODEL_RGBA, OURS_RGBA].some((c) => c.join() === p.join()))).toBe(true);
    expect(at(wall, 4)).toEqual([0, 0, 0, 0]);
    const floor = overlayPixels(maps, "floor");
    expect(at(floor, 7)).toEqual([...OURS_RGBA]); // our floor the model called an object
    // the stripes: both colours show where both agree
    const both = Array.from({ length: 8 }, (_, i) => at(overlayPixels({ ...maps, width: 8, height: 1,
      codes: new Uint8Array(8).fill(1), ours: new Uint8Array(8).fill(1) }, "floor"), i).join());
    expect(new Set(both)).toEqual(new Set([MODEL_RGBA.join(), OURS_RGBA.join()]));
  });

  it("formats the numbers", () => {
    expect(pct(12.345)).toBe("12.3 %");
    expect(ratio(0.876)).toBe("88 %");
    expect(ratio(null)).toBe("—");
  });
});
