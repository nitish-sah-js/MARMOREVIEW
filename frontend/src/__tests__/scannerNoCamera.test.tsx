/**
 * The scanner without a live camera (a plain http address, or the camera refused): it says so in
 * plain words and offers the phone's own camera app (a file input with `capture`), instead of a
 * "Take photo" button that can never be pressed.
 */
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { TileScanner } from "../components/TileScanner";
import type { TileScan } from "../hooks/useTileScan";

function scan(): TileScan {
  return {
    step: "camera", photoUrl: null, corners: [[0, 0], [1, 0], [1, 1], [0, 1]], found: false, sharp: null, error: null,
    openCamera: vi.fn(), choose: vi.fn(async () => {}), offer: vi.fn(async () => {}), shoot: vi.fn(async () => {}),
    setCorners: vi.fn(), wholePhoto: vi.fn(), confirm: vi.fn(async () => {}), asItIs: vi.fn(), close: vi.fn(),
  };
}

afterEach(() => {
  vi.unstubAllGlobals();
  Reflect.deleteProperty(navigator, "mediaDevices");
});

describe("the scanner without a live camera", () => {
  it("offers the phone's own camera instead of a dead button, in plain words", async () => {
    const s = scan();
    render(<TileScanner scan={s} />); // jsdom has no camera: like a phone on a plain http address
    const sentence = await screen.findByText(/The camera cannot open here/);
    expect(sentence.textContent).not.toMatch(/https|localhost/);
    expect(screen.queryByRole("button", { name: "Take photo" })).toBeNull();

    const take = screen.getByLabelText("Take a photo") as HTMLInputElement;
    expect(take).toHaveAttribute("capture", "environment");
    expect(take).toHaveAttribute("accept", "image/*");
    const shot = new File(["x"], "tile.jpg", { type: "image/jpeg" });
    await userEvent.upload(take, shot);
    expect(s.choose).toHaveBeenCalledWith(shot);
    // a photo already on the phone can still be chosen
    expect(screen.getByLabelText("Choose a photo")).not.toHaveAttribute("capture");
  });

  it("offers it too when the camera was refused", async () => {
    vi.stubGlobal("isSecureContext", true);
    Object.defineProperty(navigator, "mediaDevices", {
      configurable: true,
      value: { getUserMedia: vi.fn(async () => { throw new DOMException("no", "NotAllowedError"); }) },
    });
    render(<TileScanner scan={scan()} />);
    expect(await screen.findByText(/The camera was not allowed/)).toBeInTheDocument();
    expect(screen.getByLabelText("Take a photo")).toHaveAttribute("capture", "environment");
  });
});
