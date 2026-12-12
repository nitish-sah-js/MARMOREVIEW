/**
 * Opening a photo in the browser: its size from the JPEG header (no decode), the shrink while
 * decoding where the browser can, the <img> when `createImageBitmap` refuses the photo, and a
 * plain sentence when nothing can open it.
 *
 * jsdom has no canvas, no `createImageBitmap` and no image decoding: those are stood in for.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { stillSize } from "../hooks/useCamera";
import { downscaleImage, imageSize, jpegSize, shrinkForUpload, UNREADABLE_PHOTO, UnreadablePhotoError } from "../lib/image";

/** A JPEG's header: SOI, an EXIF block with the orientation (if any), and the frame header. */
function jpeg(width: number, height: number, orientation?: number): Uint8Array {
  const bytes: number[] = [0xff, 0xd8];
  if (orientation) {
    // APP1: "Exif\0\0", a big-endian TIFF header, IFD0 with one entry (0x0112, SHORT, 1, value)
    const payload = [
      0x45, 0x78, 0x69, 0x66, 0, 0,
      0x4d, 0x4d, 0, 42, 0, 0, 0, 8,
      0, 1,
      0x01, 0x12, 0, 3, 0, 0, 0, 1, 0, orientation, 0, 0,
      0, 0, 0, 0,
    ];
    const length = payload.length + 2;
    bytes.push(0xff, 0xe1, length >> 8, length & 0xff, ...payload);
  }
  // SOF0: length 17, precision 8, height, width, 3 components
  bytes.push(0xff, 0xc0, 0, 17, 8, height >> 8, height & 0xff, width >> 8, width & 0xff, 3, 1, 0x22, 0, 2, 0x11, 1, 3, 0x11, 1);
  bytes.push(0xff, 0xda, 0, 2, 0xff, 0xd9);
  return new Uint8Array(bytes);
}

const file = (bytes: Uint8Array, name = "tile.jpg", type = "image/jpeg") => new File([bytes], name, { type });

/** What the canvas was asked to draw. */
let drawn: { w: number; h: number }[] = [];
let canvasSize: { width: number; height: number }[] = [];

beforeEach(() => {
  drawn = [];
  canvasSize = [];
  URL.createObjectURL = vi.fn(() => "blob:photo");
  URL.revokeObjectURL = vi.fn();
  HTMLCanvasElement.prototype.getContext = vi.fn(function (this: HTMLCanvasElement) {
    canvasSize.push({ width: this.width, height: this.height });
    return { drawImage: (_i: unknown, _x: number, _y: number, w: number, h: number) => drawn.push({ w, h }) };
  }) as never;
  HTMLCanvasElement.prototype.toBlob = function (cb: (b: Blob | null) => void) {
    cb(new Blob([new Uint8Array(10)], { type: "image/jpeg" }));
  };
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("the size of a JPEG, from its header", () => {
  it("reads the frame's width and height", () => {
    expect(jpegSize(jpeg(4000, 3000).buffer as ArrayBuffer)).toEqual({ width: 4000, height: 3000 });
  });

  it("turns it on its side when the EXIF says the photo was taken upright", () => {
    expect(jpegSize(jpeg(4000, 3000, 6).buffer as ArrayBuffer)).toEqual({ width: 3000, height: 4000 });
    expect(jpegSize(jpeg(4000, 3000, 3).buffer as ArrayBuffer)).toEqual({ width: 4000, height: 3000 });
  });

  it("knows nothing of what is not a JPEG", async () => {
    expect(jpegSize(new Uint8Array([0x89, 0x50, 0x4e, 0x47]).buffer as ArrayBuffer)).toBeNull();
    expect(await imageSize(new Blob(["x"]))).toBeNull();
    expect(await imageSize(file(jpeg(8000, 6000, 8)))).toEqual({ width: 6000, height: 8000 });
  });
});

describe("downscaleImage", () => {
  it("shrinks a big photo while it is decoded, upright", async () => {
    const bitmap = vi.fn(async (_b: Blob, o?: ImageBitmapOptions) => ({
      width: o?.resizeWidth ?? 8000,
      height: o?.resizeHeight ?? 6000,
      close: vi.fn(),
    }));
    vi.stubGlobal("createImageBitmap", bitmap);
    await downscaleImage(file(jpeg(8000, 6000)), 1600);
    expect(bitmap).toHaveBeenCalledTimes(1);
    expect(bitmap.mock.calls[0][1]).toMatchObject({ imageOrientation: "from-image", resizeWidth: 1600, resizeHeight: 1200 });
    expect(drawn).toEqual([{ w: 1600, h: 1200 }]);
  });

  it("asks the other way round where the engine resized before it turned the photo", async () => {
    // a portrait photo stored on its side: the engine resizes the stored picture, then turns it
    const bitmap = vi.fn(async (_b: Blob, o?: ImageBitmapOptions) =>
      o?.resizeWidth ? { width: o.resizeHeight, height: o.resizeWidth, close: vi.fn() } : { width: 6000, height: 8000, close: vi.fn() },
    );
    vi.stubGlobal("createImageBitmap", bitmap);
    await downscaleImage(file(jpeg(8000, 6000, 6)), 1600);
    expect(bitmap.mock.calls.map((c) => [c[1]?.resizeWidth, c[1]?.resizeHeight])).toEqual([[1200, 1600], [1600, 1200]]);
    expect(drawn).toEqual([{ w: 1200, h: 1600 }]);
  });

  it("falls back to an <img> when createImageBitmap refuses the photo", async () => {
    vi.stubGlobal("createImageBitmap", vi.fn(async () => {
      throw new DOMException("The source image could not be decoded.", "InvalidStateError");
    }));
    const decode = vi.fn(async () => {});
    vi.stubGlobal(
      "Image",
      class {
        src = "";
        naturalWidth = 4000;
        naturalHeight = 3000;
        decode = decode;
      },
    );
    const out = await downscaleImage(file(new Uint8Array([1, 2, 3]), "old.jpg"), 1600);
    expect(out.type).toBe("image/jpeg");
    expect(decode).toHaveBeenCalled();
    expect(drawn).toEqual([{ w: 1600, h: 1200 }]);
    expect(URL.revokeObjectURL).toHaveBeenCalledWith("blob:photo");
  });

  it("falls back to an <img> where there is no createImageBitmap at all", async () => {
    vi.stubGlobal("createImageBitmap", undefined);
    vi.stubGlobal(
      "Image",
      class {
        src = "";
        naturalWidth = 800;
        naturalHeight = 600;
        decode = async () => {};
      },
    );
    await downscaleImage(file(new Uint8Array([1])), 1600);
    expect(drawn).toEqual([{ w: 800, h: 600 }]); // never made larger
  });

  it("says in plain words when this browser cannot open the photo", async () => {
    vi.stubGlobal("createImageBitmap", vi.fn(async () => {
      throw new DOMException("The source image could not be decoded.", "InvalidStateError");
    }));
    vi.stubGlobal(
      "Image",
      class {
        src = "";
        naturalWidth = 0;
        naturalHeight = 0;
        decode = async () => {
          throw new DOMException("cannot decode", "EncodingError");
        };
      },
    );
    const heic = file(new Uint8Array([0, 0, 0, 24]), "IMG_0001.HEIC", "image/heic");
    await expect(downscaleImage(heic)).rejects.toBeInstanceOf(UnreadablePhotoError);
    await expect(downscaleImage(heic)).rejects.toThrow(UNREADABLE_PHOTO);
  });
});

describe("shrinkForUpload: a tile's photo as it is uploaded", () => {
  it("sends a JPEG within the server's size as it is (nothing lost)", async () => {
    const bitmap = vi.fn();
    vi.stubGlobal("createImageBitmap", bitmap);
    const small = file(jpeg(4000, 3000, 6));
    expect(await shrinkForUpload(small)).toBe(small);
    expect(bitmap).not.toHaveBeenCalled();
  });

  it("shrinks a 50 MP photo to 4096 px on its long side, as an upright JPEG under its own name", async () => {
    vi.stubGlobal(
      "createImageBitmap",
      vi.fn(async (_b: Blob, o?: ImageBitmapOptions) => ({ width: o?.resizeWidth ?? 8160, height: o?.resizeHeight ?? 6120, close: vi.fn() })),
    );
    const out = await shrinkForUpload(file(jpeg(8160, 6120), "slab.jpeg"));
    expect(out.name).toBe("slab.jpg");
    expect(out.type).toBe("image/jpeg");
    expect(canvasSize).toEqual([{ width: 4096, height: 3072 }]);
  });

  it("refuses a photo nothing here can open, in plain words", async () => {
    vi.stubGlobal("createImageBitmap", undefined); // jsdom's <img> has no decode(): unreadable
    await expect(shrinkForUpload(file(new Uint8Array([0]), "IMG_1.HEIC", "image/heic"))).rejects.toThrow(UNREADABLE_PHOTO);
  });

  it("sends a JPEG it cannot open as it is: the server says what it makes of it", async () => {
    vi.stubGlobal("createImageBitmap", undefined);
    const odd = file(new Uint8Array([0]), "odd.jpg");
    expect(await shrinkForUpload(odd)).toBe(odd);
  });
});

describe("the camera's still", () => {
  it("is asked for at most 4096 px on its long side, on the camera's own step", () => {
    expect(stillSize({ min: 160, max: 8160, step: 16 }, { min: 120, max: 6120, step: 16 })).toEqual({
      imageWidth: 4096,
      imageHeight: 3064,
    });
    expect(stillSize({ max: 1920 }, { max: 1080 })).toEqual({ imageWidth: 1920, imageHeight: 1080 });
    expect(stillSize(undefined, { max: 1080 })).toBeUndefined();
  });
});
