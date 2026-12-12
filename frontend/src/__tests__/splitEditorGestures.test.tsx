/**
 * Drawing a split line with a finger: press, drag and release draws a line (the second tap
 * of tap-tap used to commit a line the finger never saw, there being no hover on a touch
 * screen); tap-tap still works; a second finger or a cancelled pointer adds no line.
 *
 * jsdom gives every element a zero rect, so a pointer's clientX / clientY are image px here.
 */
import { fireEvent, render } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SplitEditor } from "../components/SplitEditor";
import type { SplitLine } from "../lib/partition";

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

const W = 100;
const H = 80;
const ctx = new Proxy(
  {},
  {
    get: (_, k) =>
      k === "getImageData"
        ? () => ({ data: new Uint8ClampedArray(W * H * 4).fill(255) }) // the whole photo is the surface
        : k === "measureText"
          ? () => ({ width: 10 })
          : () => undefined,
  },
);

class FakeImage {
  onload: (() => void) | null = null;
  constructor(public src = "") {
    setTimeout(() => this.onload?.(), 0);
  }
}

class FakeImageData {
  data: Uint8ClampedArray;
  constructor(public width: number, public height: number) {
    this.data = new Uint8ClampedArray(width * height * 4);
  }
}

beforeEach(() => {
  vi.stubGlobal("Image", FakeImage);
  vi.stubGlobal("ImageData", FakeImageData);
  HTMLCanvasElement.prototype.getContext = vi.fn(() => ctx) as never;
});
afterEach(() => vi.unstubAllGlobals());

function editor(lines: SplitLine[] = []) {
  const onAddLine = vi.fn();
  const onMoveLine = vi.fn();
  const { container } = render(
    <SplitEditor
      imageUrl="/files/rooms/x.jpg"
      maskUrl="/files/scans/r/wall-1.png"
      width={W}
      height={H}
      lines={lines}
      selected={null}
      tool="draw"
      onAddLine={onAddLine}
      onMoveLine={onMoveLine}
      onPick={() => {}}
    />,
  );
  return { canvas: container.querySelector("canvas") as HTMLCanvasElement, onAddLine, onMoveLine };
}

const at = (id: number, x: number, y: number) => ({ pointerId: id, pointerType: "touch", clientX: x, clientY: y, button: 0 });

describe("a split line drawn with a finger", () => {
  it("is drawn by press, drag and release", () => {
    const { canvas, onAddLine } = editor();
    fireEvent.pointerDown(canvas, at(1, 10, 40));
    fireEvent.pointerMove(canvas, at(1, 40, 40));
    fireEvent.pointerUp(canvas, at(1, 90, 42));
    expect(onAddLine).toHaveBeenCalledWith([10, 40, 90, 42]);
  });

  it("is still drawn by two taps, ending where the second finger lifts", () => {
    const { canvas, onAddLine } = editor();
    fireEvent.pointerDown(canvas, at(1, 10, 40));
    fireEvent.pointerUp(canvas, at(1, 11, 40));
    expect(onAddLine).not.toHaveBeenCalled(); // a tap: the line's first end
    fireEvent.pointerDown(canvas, at(2, 80, 40));
    expect(onAddLine).not.toHaveBeenCalled(); // the line shows and follows the finger...
    fireEvent.pointerMove(canvas, at(2, 85, 45));
    fireEvent.pointerUp(canvas, at(2, 90, 50)); // ...and ends where it lifts
    expect(onAddLine).toHaveBeenCalledWith([10, 40, 90, 50]);
  });

  it("is not added when a second finger comes down (the start of a pinch)", () => {
    const { canvas, onAddLine } = editor();
    fireEvent.pointerDown(canvas, at(1, 10, 40));
    fireEvent.pointerMove(canvas, at(1, 30, 40));
    fireEvent.pointerDown(canvas, at(2, 70, 40));
    fireEvent.pointerMove(canvas, at(1, 5, 40));
    fireEvent.pointerMove(canvas, at(2, 95, 40));
    fireEvent.pointerUp(canvas, at(1, 5, 40));
    fireEvent.pointerUp(canvas, at(2, 95, 40));
    expect(onAddLine).not.toHaveBeenCalled();
    // after the pinch, a tap starts a line again: nothing of the pinch is left over
    fireEvent.pointerDown(canvas, at(3, 20, 10));
    fireEvent.pointerMove(canvas, at(3, 40, 30));
    fireEvent.pointerUp(canvas, at(3, 60, 50));
    expect(onAddLine).toHaveBeenCalledWith([20, 10, 60, 50]);
  });

  it("is not added when the browser cancels the pointer", () => {
    const { canvas, onAddLine } = editor();
    fireEvent.pointerDown(canvas, at(1, 10, 40));
    fireEvent.pointerMove(canvas, at(1, 60, 40));
    fireEvent.pointerCancel(canvas, { pointerId: 1, pointerType: "touch" });
    fireEvent.pointerUp(canvas, at(1, 60, 40));
    expect(onAddLine).not.toHaveBeenCalled();
  });

  it("moves a line by its handle (a control for the case below)", () => {
    const { canvas, onMoveLine } = editor([[10, 10, 10, 70]]);
    fireEvent.pointerDown(canvas, at(1, 10, 70));
    fireEvent.pointerMove(canvas, at(1, 40, 70));
    fireEvent.pointerUp(canvas, at(1, 50, 70));
    expect(onMoveLine).toHaveBeenCalledWith(0, [10, 10, 50, 70]);
  });

  it("does not move a line when a second finger comes down during its drag", () => {
    const { canvas, onMoveLine } = editor([[10, 10, 10, 70]]);
    fireEvent.pointerDown(canvas, at(1, 10, 70)); // the end handle
    fireEvent.pointerMove(canvas, at(1, 40, 70));
    fireEvent.pointerDown(canvas, at(2, 80, 20));
    fireEvent.pointerUp(canvas, at(1, 50, 70));
    fireEvent.pointerUp(canvas, at(2, 80, 20));
    expect(onMoveLine).not.toHaveBeenCalled();
  });
});
