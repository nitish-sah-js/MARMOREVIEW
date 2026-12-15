/**
 * Uploading a room photo.
 *
 * The browser shrinks the photo (the server would do the same) and sends the
 * original's first 64 KB along, because the shrink drops the EXIF block where
 * the photo's focal length lives - and without it the server has to guess the
 * focal length itself.
 */
import { describe, expect, it, vi, beforeEach, afterEach } from "vitest";

import { aheadWords, EXIF_HEAD_BYTES, prepareRoomUpload } from "../lib/roomUpload";

beforeEach(() => {
  // jsdom has no canvas and no createImageBitmap.
  vi.stubGlobal("createImageBitmap", async () => ({ width: 4000, height: 3000, close: () => {} }));
  HTMLCanvasElement.prototype.getContext = vi.fn(() => ({
    drawImage: vi.fn(),
  })) as never;
  HTMLCanvasElement.prototype.toBlob = function (cb: (b: Blob | null) => void) {
    cb(new Blob([new Uint8Array(10)], { type: "image/jpeg" }));
  };
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("prepareRoomUpload", () => {
  it("sends the photo and the head with its EXIF", async () => {
    const bytes = new Uint8Array(EXIF_HEAD_BYTES * 2).map((_, i) => i % 251);
    const file = new File([bytes], "room.jpg", { type: "image/jpeg" });
    const { blob, form } = await prepareRoomUpload(file);

    expect(blob.size).toBeGreaterThan(0);
    expect(form.get("image")).toBeInstanceOf(Blob);
    const head = form.get("exif_head");
    expect(head).toBeInstanceOf(Blob);
    // The head is the *start* of the original (the EXIF block is there), and it
    // is smaller than the photo: the upload stays small.
    expect((head as Blob).size).toBe(EXIF_HEAD_BYTES);
    expect((head as Blob).size).toBeLessThan(file.size);
  });
});

describe("the upload's ticket", () => {
  it("goes with every upload, a new one each time, as the server takes it", async () => {
    const file = new File([new Uint8Array(10)], "room.jpg", { type: "image/jpeg" });
    const first = await prepareRoomUpload(file);
    const second = await prepareRoomUpload(file);

    expect(first.form.get("ticket")).toBe(first.ticket);
    expect(first.ticket).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
    expect(second.ticket).not.toBe(first.ticket);
  });
});

describe("aheadWords", () => {
  it("says how many rooms are before this one, and nothing when it is this one's turn", () => {
    expect(aheadWords(1)).toBe("1 room ahead of yours");
    expect(aheadWords(3)).toBe("3 rooms ahead of yours");
    expect(aheadWords(0)).toBeNull();
    expect(aheadWords(null)).toBeNull();
  });
});
