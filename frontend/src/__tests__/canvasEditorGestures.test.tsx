/**
 * The editor's canvas under fingers: one pointer draws at a time, a second finger drops the
 * stroke in progress (nothing is sent: the reflex pinch used to submit a zig-zag Add / Cut),
 * a cancelled pointer sends nothing, lines end where the pointer was released, a tap selects
 * on release, and a finger near a yellow corner draws instead of moving the corner.
 *
 * jsdom gives every element a zero rect, so a pointer's clientX / clientY are image px here.
 */
import { fireEvent, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Pt } from "../api";
import { CanvasEditor, type EditTool, type LoopShape } from "../components/CanvasEditor";

// jsdom has no PointerEvent: without one a pointer event carries no clientX, pointerId or
// pointerType. This stand-in is a MouseEvent with the pointer's fields.
if (typeof window.PointerEvent === "undefined") {
  class PointerEventStandIn extends MouseEvent {
    readonly pointerId: number;
    readonly pointerType: string;
    constructor(type: string, init: PointerEventInit = {}) {
      super(type, init);
      this.pointerId = init.pointerId ?? 0;
      this.pointerType = init.pointerType ?? "mouse";
    }
  }
  (window as unknown as { PointerEvent: typeof PointerEventStandIn }).PointerEvent = PointerEventStandIn;
}

const ctx = new Proxy({}, { get: (_, k) => (k === "measureText" ? () => ({ width: 10 }) : () => undefined) });

class FakeImage {
  onload: (() => void) | null = null;
  constructor(public src = "") {
    setTimeout(() => this.onload?.(), 0);
  }
}

beforeEach(() => {
  vi.stubGlobal("Image", FakeImage);
  HTMLCanvasElement.prototype.getContext = vi.fn(() => ctx) as never;
});
afterEach(() => vi.unstubAllGlobals());

const QUAD: Pt[] = [
  [100, 100],
  [900, 100],
  [900, 700],
  [100, 700],
];

function editor(over: { tool?: EditTool; shape?: LoopShape; measuring?: boolean; draft?: Pt[]; exclude?: boolean; locked?: boolean } = {}) {
  const on = {
    onLoop: vi.fn(),
    onEdge: vi.fn(),
    onMeasure: vi.fn(),
    onQuadChange: vi.fn(),
    onAddPoint: vi.fn(),
    onDraftPoint: vi.fn(),
    onDraftClose: vi.fn(),
  };
  const { container } = render(
    <CanvasEditor
      imageUrl="/files/rooms/x.jpg"
      width={1000}
      height={800}
      overlay={null}
      points={[]}
      quad={QUAD}
      planeSize={() => [3000, 2000]}
      grid={null}
      measuring={over.measuring ?? false}
      measure={null}
      tool={over.tool ?? "add"}
      shape={over.shape ?? "freehand"}
      draft={over.draft ?? []}
      exclude={over.exclude}
      locked={over.locked}
      {...on}
    />,
  );
  const canvas = container.querySelector("canvas.editor-canvas:not(.editor-live)") as HTMLCanvasElement;
  return { canvas, on };
}

type Kind = "touch" | "mouse";
const down = (el: Element, id: number, x: number, y: number, pointerType: Kind = "touch", extra: object = {}) =>
  fireEvent.pointerDown(el, { pointerId: id, pointerType, clientX: x, clientY: y, button: 0, ...extra });
const move = (el: Element, id: number, x: number, y: number, pointerType: Kind = "touch") =>
  fireEvent.pointerMove(el, { pointerId: id, pointerType, clientX: x, clientY: y });
const up = (el: Element, id: number, x: number, y: number, pointerType: Kind = "touch", extra: object = {}) =>
  fireEvent.pointerUp(el, { pointerId: id, pointerType, clientX: x, clientY: y, button: 0, ...extra });
const cancel = (el: Element, id: number, pointerType: Kind = "touch") =>
  fireEvent.pointerCancel(el, { pointerId: id, pointerType });

/** A square loop's corners, walked in 20 px steps (well over the 8 points a loop needs). */
function square(x0: number, y0: number, size: number): Pt[] {
  const pts: Pt[] = [];
  const sides: [number, number][] = [
    [1, 0],
    [0, 1],
    [-1, 0],
    [0, -1],
  ];
  let [x, y] = [x0, y0];
  for (const [dx, dy] of sides)
    for (let i = 0; i < size / 20; i++) {
      x += dx * 20;
      y += dy * 20;
      pts.push([x, y]);
    }
  return pts;
}

describe("one finger draws", () => {
  it("sends a freehand loop when the finger lifts (a control for the cases below)", () => {
    const { canvas, on } = editor();
    down(canvas, 1, 300, 300);
    for (const [x, y] of square(300, 300, 200)) move(canvas, 1, x, y);
    up(canvas, 1, 300, 300);
    expect(on.onLoop).toHaveBeenCalledTimes(1);
    expect(on.onLoop.mock.calls[0][0].length).toBeGreaterThanOrEqual(8);
  });

  it("ends the Edge line where the finger lifted, not at its last move", () => {
    const { canvas, on } = editor({ tool: "edge" });
    down(canvas, 1, 200, 400);
    move(canvas, 1, 300, 400);
    up(canvas, 1, 420, 410);
    expect(on.onEdge).toHaveBeenCalledWith([
      [200, 400],
      [420, 410],
    ]);
  });

  it("ends the measuring line where the finger lifted", () => {
    const { canvas, on } = editor({ measuring: true });
    down(canvas, 1, 200, 400);
    move(canvas, 1, 250, 400);
    up(canvas, 1, 500, 400);
    expect(on.onMeasure).toHaveBeenCalledWith([
      [200, 400],
      [500, 400],
    ]);
  });
});

describe("a second finger", () => {
  it("drops the freehand loop in progress: nothing is sent", () => {
    const { canvas, on } = editor({ tool: "cut" });
    down(canvas, 1, 300, 300);
    for (const [x, y] of square(300, 300, 200).slice(0, 15)) move(canvas, 1, x, y);
    down(canvas, 2, 600, 600); // the reflex pinch: both fingers spread apart
    for (let i = 1; i <= 12; i++) {
      move(canvas, 1, 300 - 15 * i, 300 + 10 * i);
      move(canvas, 2, 600 + 15 * i, 600 - 10 * i);
    }
    up(canvas, 1, 120, 420);
    up(canvas, 2, 780, 480);
    expect(on.onLoop).not.toHaveBeenCalled();
  });

  it("adds no point to a points shape, from either finger", () => {
    const { canvas, on } = editor({ shape: "points" });
    down(canvas, 1, 300, 300);
    down(canvas, 2, 500, 500);
    up(canvas, 2, 520, 520);
    up(canvas, 1, 300, 300);
    expect(on.onDraftPoint).not.toHaveBeenCalled();
    expect(on.onDraftClose).not.toHaveBeenCalled();
  });

  it("drops an Edge line and a Click tap", () => {
    const edge = editor({ tool: "edge" });
    down(edge.canvas, 1, 200, 400);
    move(edge.canvas, 1, 400, 400);
    down(edge.canvas, 2, 600, 600);
    up(edge.canvas, 1, 400, 400);
    up(edge.canvas, 2, 600, 600);
    expect(edge.on.onEdge).not.toHaveBeenCalled();

    const click = editor({ tool: "click" });
    down(click.canvas, 1, 200, 400);
    down(click.canvas, 2, 600, 600);
    up(click.canvas, 1, 200, 400);
    up(click.canvas, 2, 600, 600);
    expect(click.on.onAddPoint).not.toHaveBeenCalled();
  });

  it("lets the finger left after a pinch draw nothing until it lifts", () => {
    const { canvas, on } = editor();
    down(canvas, 1, 300, 300);
    down(canvas, 2, 600, 600);
    up(canvas, 2, 600, 600); // one finger of the pinch lifts, the other stays and moves
    for (const [x, y] of square(300, 300, 200)) move(canvas, 1, x, y);
    up(canvas, 1, 300, 300);
    expect(on.onLoop).not.toHaveBeenCalled();
    // and after both lifted, one finger draws again
    down(canvas, 3, 300, 300);
    for (const [x, y] of square(300, 300, 200)) move(canvas, 3, x, y);
    up(canvas, 3, 300, 300);
    expect(on.onLoop).toHaveBeenCalledTimes(1);
  });
});

describe("a cancelled pointer (the browser took it) sends nothing", () => {
  it("drops the loop, the measuring line and the corner drag", () => {
    const loop = editor();
    down(loop.canvas, 1, 300, 300);
    for (const [x, y] of square(300, 300, 200)) move(loop.canvas, 1, x, y);
    cancel(loop.canvas, 1);
    expect(loop.on.onLoop).not.toHaveBeenCalled();

    const measure = editor({ measuring: true });
    down(measure.canvas, 1, 200, 400);
    move(measure.canvas, 1, 500, 400);
    cancel(measure.canvas, 1);
    expect(measure.on.onMeasure).not.toHaveBeenCalled();

    const corner = editor({ tool: "corners" });
    down(corner.canvas, 1, 105, 105);
    move(corner.canvas, 1, 160, 150);
    cancel(corner.canvas, 1);
    expect(corner.on.onQuadChange).not.toHaveBeenCalled();
  });
});

describe("the yellow corners", () => {
  it("are not moved by a finger drawing with Add near one", () => {
    const { canvas, on } = editor({ tool: "add" });
    down(canvas, 1, 105, 105); // 7 px from the corner at (100, 100)
    for (const [x, y] of square(105, 105, 200)) move(canvas, 1, x, y);
    up(canvas, 1, 105, 105);
    expect(on.onQuadChange).not.toHaveBeenCalled();
    expect(on.onLoop).toHaveBeenCalledTimes(1);
  });

  it("move with the Corners tool, and a tap on one moves nothing", () => {
    const { canvas, on } = editor({ tool: "corners" });
    down(canvas, 1, 130, 125); // a fingertip's reach from (100, 100)
    move(canvas, 1, 150, 140);
    up(canvas, 1, 160, 150);
    expect(on.onQuadChange).toHaveBeenCalledWith([[160, 150], QUAD[1], QUAD[2], QUAD[3]]);

    on.onQuadChange.mockClear();
    down(canvas, 2, 900, 700);
    up(canvas, 2, 902, 701);
    expect(on.onQuadChange).not.toHaveBeenCalled();
  });

  it("still move with a mouse under any tool, as before", () => {
    const { canvas, on } = editor({ tool: "add" });
    down(canvas, 1, 105, 105, "mouse");
    move(canvas, 1, 150, 150, "mouse");
    up(canvas, 1, 150, 150, "mouse");
    expect(on.onQuadChange).toHaveBeenCalledWith([[150, 150], QUAD[1], QUAD[2], QUAD[3]]);
    expect(on.onLoop).not.toHaveBeenCalled();
  });
});

describe("the Click tool", () => {
  it("selects when the finger lifts, and not after a drag", () => {
    const { canvas, on } = editor({ tool: "click" });
    down(canvas, 1, 400, 300);
    expect(on.onAddPoint).not.toHaveBeenCalled();
    up(canvas, 1, 402, 301);
    expect(on.onAddPoint).toHaveBeenCalledWith({ x: 400, y: 300, label: 1 });

    on.onAddPoint.mockClear();
    down(canvas, 2, 400, 300);
    move(canvas, 2, 480, 300); // brushed across the canvas
    up(canvas, 2, 480, 300);
    expect(on.onAddPoint).not.toHaveBeenCalled();
  });

  it("excludes with the Exclude switch (a finger) and with the right button (a mouse)", () => {
    const touch = editor({ tool: "click", exclude: true });
    down(touch.canvas, 1, 400, 300);
    up(touch.canvas, 1, 400, 300);
    expect(touch.on.onAddPoint).toHaveBeenCalledWith({ x: 400, y: 300, label: 0 });

    const mouse = editor({ tool: "click" });
    down(mouse.canvas, 1, 400, 300, "mouse", { button: 2 });
    up(mouse.canvas, 1, 400, 300, "mouse", { button: 2 });
    expect(mouse.on.onAddPoint).toHaveBeenCalledWith({ x: 400, y: 300, label: 0 });
  });
});

describe("the points shape", () => {
  it("places a point where the finger lifts, and closes on the first point", () => {
    const { canvas, on } = editor({ shape: "points" });
    down(canvas, 1, 300, 300);
    move(canvas, 1, 310, 305);
    up(canvas, 1, 312, 306);
    expect(on.onDraftPoint).toHaveBeenCalledWith([312, 306]);

    const closing = editor({ shape: "points", draft: [[300, 300], [500, 300], [500, 500]] });
    down(closing.canvas, 1, 315, 310); // within a fingertip of the first point
    up(closing.canvas, 1, 315, 310);
    expect(closing.on.onDraftClose).toHaveBeenCalledTimes(1);
    expect(closing.on.onDraftPoint).not.toHaveBeenCalled();
  });
});

describe("while an edit is being made", () => {
  it("takes no stroke (it would be lost)", () => {
    const { canvas, on } = editor({ locked: true });
    down(canvas, 1, 300, 300);
    for (const [x, y] of square(300, 300, 200)) move(canvas, 1, x, y);
    up(canvas, 1, 300, 300);
    expect(on.onLoop).not.toHaveBeenCalled();
  });
});
