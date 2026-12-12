/** The editor's two-finger zoom (`lib/scale.ts`): pure maths, no DOM. */
import { describe, expect, it } from "vitest";

import { clampView, IDENTITY_VIEW, MAX_ZOOM, parseDecimal, pinchView, viewTransform } from "../lib/scale";

const W = 400;
const H = 300;

describe("pinchView", () => {
  it("zooms by the fingers' spread and keeps the point between them under them", () => {
    // fingers 100 px apart around (200, 150), spread to 200 px apart around the same point
    const v = pinchView(IDENTITY_VIEW, [150, 150], [250, 150], [100, 150], [300, 150], W, H);
    expect(v.z).toBeCloseTo(2);
    // the box point (200, 150) still shows at (200, 150)
    expect(v.x + v.z * 200).toBeCloseTo(200);
    expect(v.y + v.z * 150).toBeCloseTo(150);
  });

  it("pans when both fingers move together, within the canvas's edges", () => {
    const zoomed = { z: 2, x: -200, y: -150 };
    const v = pinchView(zoomed, [100, 100], [200, 100], [150, 120], [250, 120], W, H);
    expect(v.z).toBeCloseTo(2);
    expect(v.x).toBeCloseTo(-150);
    expect(v.y).toBeCloseTo(-130);
    // dragged far past the edge: the canvas still fills the box
    const far = pinchView(zoomed, [100, 100], [200, 100], [900, 900], [1000, 900], W, H);
    expect(far).toEqual({ z: 2, x: 0, y: 0 });
  });

  it("never zooms out past the whole photo nor in past MAX_ZOOM", () => {
    expect(pinchView(IDENTITY_VIEW, [100, 100], [300, 100], [190, 100], [210, 100], W, H)).toEqual(IDENTITY_VIEW);
    expect(pinchView(IDENTITY_VIEW, [199, 100], [201, 100], [0, 100], [400, 100], W, H).z).toBe(MAX_ZOOM);
  });

  it("does not zoom when the fingers start on one spot", () => {
    expect(pinchView(IDENTITY_VIEW, [100, 100], [100, 100], [50, 100], [300, 100], W, H).z).toBe(1);
  });
});

describe("clampView", () => {
  it("keeps a resized box covered", () => {
    expect(clampView({ z: 2, x: -700, y: -500 }, W, H)).toEqual({ z: 2, x: -400, y: -300 });
    expect(clampView({ z: NaN, x: 5, y: 5 }, W, H)).toEqual(IDENTITY_VIEW);
  });

  it("has no transform at the whole photo", () => {
    expect(viewTransform(IDENTITY_VIEW)).toBeUndefined();
    expect(viewTransform({ z: 2, x: -10, y: -20 })).toBe("translate(-10px, -20px) scale(2)");
  });
});

describe("parseDecimal", () => {
  it("reads what a phone's decimal keypad types", () => {
    expect(parseDecimal("0.8")).toBe(0.8);
    expect(parseDecimal(".8")).toBe(0.8);
    expect(parseDecimal("1,5")).toBe(1.5);
    expect(parseDecimal(" 2 ")).toBe(2);
    expect(parseDecimal("3.")).toBe(3);
  });

  it("is null for an empty or unfinished entry", () => {
    for (const s of ["", " ", ".", "1.2.3", "abc", "-1", "1e3"]) expect(parseDecimal(s)).toBeNull();
  });
});
