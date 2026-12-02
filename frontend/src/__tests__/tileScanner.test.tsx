/** The scanner: the corners a seller can drag, and what it does when there is no camera. */
import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { TileScanner } from "../components/TileScanner";
import type { TileScan } from "../hooks/useTileScan";
import type { Corners } from "../lib/tileOutline";

const CORNERS: Corners = [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]];

// jsdom has no PointerEvent: without one, a pointer event carries no clientX. Every browser
// the scanner runs in has it; this stand-in is a MouseEvent with the pointer's id.
if (typeof window.PointerEvent === "undefined") {
  class PointerEventStandIn extends MouseEvent {
    readonly pointerId: number;
    constructor(type: string, init: PointerEventInit = {}) {
      super(type, init);
      this.pointerId = init.pointerId ?? 0;
    }
  }
  (window as unknown as { PointerEvent: typeof PointerEventStandIn }).PointerEvent = PointerEventStandIn;
}

function scan(over: Partial<TileScan> = {}): TileScan {
  return {
    step: "adjust", photoUrl: "blob:photo", corners: CORNERS, found: true, sharp: true, error: null,
    openCamera: vi.fn(), choose: vi.fn(async () => {}), offer: vi.fn(async () => {}), shoot: vi.fn(async () => {}), setCorners: vi.fn(),
    wholePhoto: vi.fn(), confirm: vi.fn(async () => {}), asItIs: vi.fn(), close: vi.fn(), ...over,
  };
}

afterEach(() => vi.unstubAllGlobals());

describe("TileScanner", () => {
  it("shows nothing while it is closed", () => {
    const { container } = render(<TileScanner scan={scan({ step: "closed" })} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("says what was found, and offers the three ways on", async () => {
    const s = scan();
    render(<TileScanner scan={s} />);
    expect(screen.getByText("This is the tile we found. Drag a corner if it is off.")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Use this tile" }));
    expect(s.confirm).toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Whole photo" }));
    expect(s.wholePhoto).toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Use the photo as it is" }));
    expect(s.asItIs).toHaveBeenCalled();
  });

  it("asks for the corners when no tile was found", () => {
    render(<TileScanner scan={scan({ found: false })} />);
    expect(screen.getByText("We could not find the tile's edges. Drag the corners onto them.")).toBeInTheDocument();
  });

  it("warns about a blurred photo without refusing it", () => {
    render(<TileScanner scan={scan({ sharp: false })} />);
    expect(screen.getByText("This photo looks blurred. Hold the phone still and take it again for sharp edges.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Use this tile" })).toBeEnabled();
  });

  it("moves a corner with the arrow keys", () => {
    const s = scan();
    render(<TileScanner scan={s} />);
    fireEvent.keyDown(screen.getByRole("button", { name: "Top left corner" }), { key: "ArrowRight" });
    expect(s.setCorners).toHaveBeenCalledWith([[0.205, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]]);
  });

  it("drags a corner to where the finger goes, inside the photo", () => {
    const s = scan();
    render(<TileScanner scan={s} />);
    const stage = screen.getByTestId("scanner-stage");
    stage.getBoundingClientRect = () => ({ left: 0, top: 0, width: 400, height: 300, right: 400, bottom: 300, x: 0, y: 0, toJSON: () => ({}) });
    const handle = screen.getByRole("button", { name: "Bottom right corner" });
    fireEvent.pointerDown(handle, { pointerId: 1, clientX: 320, clientY: 240 });
    fireEvent.pointerMove(stage, { pointerId: 1, clientX: 360, clientY: 270 });
    expect(s.setCorners).toHaveBeenLastCalledWith([[0.2, 0.2], [0.8, 0.2], [0.9, 0.9], [0.2, 0.8]]);
    fireEvent.pointerMove(stage, { pointerId: 1, clientX: 900, clientY: 900 });
    expect(s.setCorners).toHaveBeenLastCalledWith([[0.2, 0.2], [0.8, 0.2], [1, 1], [0.2, 0.8]]);
  });

  it("will not use corners that do not enclose a tile", () => {
    const crossed: Corners = [[0.2, 0.2], [0.8, 0.8], [0.8, 0.2], [0.2, 0.8]];
    render(<TileScanner scan={scan({ corners: crossed })} />);
    expect(screen.getByRole("button", { name: "Use this tile" })).toBeDisabled();
  });

  it("says why the camera is not there and still takes a photo", async () => {
    // jsdom has no camera at all: the same as a phone on a plain http address
    const s = scan({ step: "camera", photoUrl: null });
    render(<TileScanner scan={s} />);
    expect(await screen.findByText(/The camera cannot open here/)).toBeInTheDocument();
    const file = new File(["x"], "tile.jpg", { type: "image/jpeg" });
    await userEvent.upload(screen.getByLabelText("Choose a photo"), file);
    expect(s.choose).toHaveBeenCalledWith(file);
  });

  it("says so when the camera was refused", async () => {
    vi.stubGlobal("isSecureContext", true);
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: { getUserMedia: vi.fn(async () => { throw new DOMException("no", "NotAllowedError"); }) },
    });
    render(<TileScanner scan={scan({ step: "camera", photoUrl: null })} />);
    expect(await screen.findByText(/The camera was not allowed/)).toBeInTheDocument();
    Reflect.deleteProperty(navigator, "mediaDevices");
  });
});

describe("the photo the camera keeps", () => {
  it("keeps whichever of the still and the video frame has more pixels", async () => {
    const { largerPhoto } = await import("../hooks/useCamera");
    // found on the Android emulator: its camera's still was 176 x 144 while the video was 640 x 480
    const still = { blob: new Blob(["s"]), width: 176, height: 144 };
    const frame = { blob: new Blob(["f"]), width: 640, height: 480 };
    expect(largerPhoto(still, frame)).toBe(frame);
    const big = { blob: new Blob(["b"]), width: 4032, height: 3024 };
    expect(largerPhoto(big, frame)).toBe(big);
    expect(largerPhoto(null, frame)).toBe(frame);
    expect(largerPhoto(still, null)).toBe(still);
    expect(largerPhoto(null, null)).toBeNull();
  });
});

describe("TileScanner: never stuck", () => {
  it("can be cancelled while the tile is being found", async () => {
    const s = scan({ step: "finding", photoUrl: null });
    render(<TileScanner scan={s} />);
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(s.close).toHaveBeenCalled();
  });

  it("shows why a photo could not be taken", () => {
    render(<TileScanner scan={scan({ step: "camera", photoUrl: null, error: "The photo could not be taken." })} />);
    expect(screen.getByText("The photo could not be taken.")).toBeInTheDocument();
  });
});
