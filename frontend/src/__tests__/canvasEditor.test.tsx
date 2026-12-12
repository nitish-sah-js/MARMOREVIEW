/**
 * The editor's canvas.
 *
 * The canvas is sized in image pixels and scaled by CSS, so the drawing needs
 * to know how many image pixels a screen pixel is worth. jsdom gives every
 * element a zero-width rect, which is exactly the case that used to break:
 * `width / rect.width || 1` is Infinity (and Infinity is truthy), so the
 * canvas silently stopped drawing.
 */
import { render, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { CanvasEditor } from "../components/CanvasEditor";
import { fitScale } from "../lib/scale";

describe("fitScale", () => {
  it("is the image pixels per screen pixel", () => {
    expect(fitScale(1600, 800)).toBe(2);
    expect(fitScale(1600, 1600)).toBe(1);
  });

  it("is 1 while the canvas has no layout", () => {
    expect(fitScale(1600, 0)).toBe(1);
    expect(fitScale(1600, -5)).toBe(1);
    expect(fitScale(1600, NaN)).toBe(1);
  });
});

/** The numbers the drawing code passed to the canvas. */
const used = { lineWidth: [] as number[], radius: [] as number[] };

const ctx = {
  drawImage: vi.fn(),
  clearRect: vi.fn(),
  beginPath: vi.fn(),
  closePath: vi.fn(),
  moveTo: vi.fn(),
  lineTo: vi.fn(),
  stroke: vi.fn(),
  fill: vi.fn(),
  arc: vi.fn(),
  setLineDash: vi.fn(),
  fillText: vi.fn(),
  measureText: vi.fn(() => ({ width: 10 })),
  save: vi.fn(),
  restore: vi.fn(),
  set lineWidth(v: number) {
    used.lineWidth.push(v);
  },
  get lineWidth() {
    return 0;
  },
  set arcRadius(v: number) {
    used.radius.push(v);
  },
};

/** An Image that loads at once (jsdom does not load anything). */
class FakeImage {
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(public src = "") {
    setTimeout(() => this.onload?.(), 0);
  }
}

beforeEach(() => {
  used.lineWidth = [];
  used.radius = [];
  vi.stubGlobal("Image", FakeImage);
  HTMLCanvasElement.prototype.getContext = vi.fn(() => ctx) as never;
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("CanvasEditor", () => {
  it("draws with a finite scale when the canvas has no layout", async () => {
    render(
      <CanvasEditor
        imageUrl="/files/rooms/x.jpg"
        width={1600}
        height={1200}
        overlay={null}
        points={[{ x: 100, y: 100, label: 1 }]}
        quad={[
          [100, 100],
          [900, 100],
          [900, 700],
          [100, 700],
        ]}
        planeSize={() => [3000, 2000]}
        grid={{ tileW: 600, tileH: 600, layout: "straight", rotationDeg: 0 }}
        measuring={false}
        measure={null}
        tool="click"
        shape="freehand"
        draft={[]}
        onDraftPoint={() => {}}
        onDraftClose={() => {}}
        onAddPoint={() => {}}
        onLoop={() => {}}
        onEdge={() => {}}
        onQuadChange={() => {}}
        onMeasure={() => {}}
      />,
    );
    await waitFor(() => expect(used.lineWidth.length).toBeGreaterThan(0), { timeout: 2000 });
    for (const w of used.lineWidth) expect(Number.isFinite(w)).toBe(true);
  });

  /** The radii of the yellow corner dots drawn with a dot size. */
  async function cornerRadii(dotScale?: number): Promise<number[]> {
    ctx.arc.mockClear();
    const { unmount } = render(
      <CanvasEditor
        imageUrl="/files/rooms/x.jpg"
        width={1600}
        height={1200}
        overlay={null}
        points={[]}
        quad={[
          [100, 100],
          [900, 100],
          [900, 700],
          [100, 700],
        ]}
        planeSize={() => [3000, 2000]}
        grid={null}
        measuring={false}
        measure={null}
        tool="click"
        shape="freehand"
        draft={[]}
        onDraftPoint={() => {}}
        onDraftClose={() => {}}
        onAddPoint={() => {}}
        onLoop={() => {}}
        onEdge={() => {}}
        onQuadChange={() => {}}
        onMeasure={() => {}}
        dotScale={dotScale}
      />,
    );
    await waitFor(() => expect(ctx.arc.mock.calls.length).toBeGreaterThanOrEqual(4), { timeout: 2000 });
    const radii = ctx.arc.mock.calls.slice(-4).map((c) => c[2] as number);
    unmount();
    return radii;
  }

  it("draws the corner dots at the chosen dot size", async () => {
    const normal = await cornerRadii();
    const half = await cornerRadii(0.5);
    expect(normal.every((r) => r === 8)).toBe(true); // scale 1 in jsdom (no layout)
    expect(half.every((r) => r === 4)).toBe(true);
  });
});
