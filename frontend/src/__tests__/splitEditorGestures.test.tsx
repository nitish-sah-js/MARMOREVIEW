/**
 * Drawing a split line with a finger: press, drag and release draws a line (the second tap
 * of tap-tap used to commit a line the finger never saw, there being no hover on a touch
 * screen); tap-tap still works; a second finger or a cancelled pointer adds no line.
 *
 * jsdom gives every element a zero rect, so a pointer's clientX / clientY are image px here.
 */
import { act, fireEvent, render } from "@testing-library/react";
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

function editor(lines: SplitLine[] = [], extra: Partial<Parameters<typeof SplitEditor>[0]> = {}) {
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
      {...extra}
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

describe("the half guides", () => {
  it("are never those of the surface before, while the next one's mask is on its way", async () => {
    const plane = { quad: [[0, 0], [W, 0], [W, H], [0, H]] as [number, number][], width_mm: 1000, height_mm: 800 };
    const onAddLine = vi.fn();
    const at2 = (maskUrl: string) => (
      <SplitEditor imageUrl="/files/rooms/x.jpg" maskUrl={maskUrl} width={W} height={H} lines={[]} selected={null}
        tool="draw" plane={plane} onAddLine={onAddLine} onMoveLine={() => {}} onPick={() => {}} />
    );
    const { container, rerender } = render(at2("/files/scans/r/wall-1.png?v=1"));
    await act(() => new Promise((r) => setTimeout(r, 20)));
    vi.stubGlobal("Image", class { src = ""; }); // the next mask never comes
    const draw = () => {
      const canvas = container.querySelector("canvas")!;
      fireEvent.pointerDown(canvas, { ...at(1, 10, 45), pointerType: "mouse" });
      fireEvent.pointerMove(canvas, { ...at(1, 60, 45), pointerType: "mouse" });
      fireEvent.pointerUp(canvas, { ...at(1, 90, 45), pointerType: "mouse" });
    };
    rerender(at2("/files/scans/r/wall-1.png?v=2")); // the same wall, saved again: its guides stay
    draw();
    expect(onAddLine).toHaveBeenLastCalledWith([10, 40, 90, 40]);
    rerender(at2("/files/scans/r/wall-2.png?v=2"));
    draw();
    expect(onAddLine).toHaveBeenLastCalledWith([10, 45, 90, 45]);
  });

  /** A wall that fills the photo: its middles are x = 50 and y = 40. */
  const plane = { quad: [[0, 0], [W, 0], [W, H], [0, H]] as [number, number][], width_mm: 1000, height_mm: 800 };
  const loaded = () => new Promise((r) => setTimeout(r, 20)); // the mask, which the guides come from
  const mouse = (x: number, y: number) => ({ ...at(1, x, y), pointerType: "mouse" });

  it("take a line drawn near one of them", async () => {
    const { canvas, onAddLine } = editor([], { plane });
    await act(loaded);
    fireEvent.pointerDown(canvas, mouse(10, 45));
    fireEvent.pointerMove(canvas, mouse(60, 46));
    fireEvent.pointerUp(canvas, mouse(90, 46));
    expect(onAddLine).toHaveBeenCalledWith([10, 40, 90, 40]);
  });

  it("leave a line further away where it was drawn", async () => {
    const { canvas, onAddLine } = editor([], { plane });
    await act(loaded);
    fireEvent.pointerDown(canvas, mouse(10, 60));
    fireEvent.pointerMove(canvas, mouse(60, 60));
    fireEvent.pointerUp(canvas, mouse(90, 60));
    expect(onAddLine).toHaveBeenCalledWith([10, 60, 90, 60]);
  });

  it("take a line dragged near one of them", async () => {
    const { canvas, onMoveLine } = editor([[20, 10, 80, 10]], { plane });
    await act(loaded);
    fireEvent.pointerDown(canvas, mouse(50, 10));
    fireEvent.pointerMove(canvas, mouse(50, 30));
    fireEvent.pointerUp(canvas, mouse(50, 36));
    expect(onMoveLine).toHaveBeenCalledWith(0, [20, 40, 80, 40]);
  });

  it("are there only while drawing: a line moved with Pick part stays where it is dropped", async () => {
    const { canvas, onMoveLine } = editor([[20, 10, 80, 10]], { plane, tool: "pick" });
    await act(loaded);
    fireEvent.pointerDown(canvas, mouse(50, 10));
    fireEvent.pointerMove(canvas, mouse(50, 30));
    fireEvent.pointerUp(canvas, mouse(50, 36));
    expect(onMoveLine).toHaveBeenCalledWith(0, [20, 36, 80, 36]);
  });
});
