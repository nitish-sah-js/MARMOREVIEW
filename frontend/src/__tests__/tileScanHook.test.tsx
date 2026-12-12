/**
 * The tile scan's flow when things are slow, fail or are cancelled: the seller is never
 * stuck, and a late answer never reopens a scanner the seller has left.
 * (Found by the branch's final review.)
 */
import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { type ScanResult, SCAN_TIMEOUT_MS, useTileScan } from "../hooks/useTileScan";

vi.mock("../lib/image", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../lib/image")>()),
  downscaleImage: vi.fn(async (f: Blob) => f),
}));

const FOUND = { corners: [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]], found: true, aspect: 2, blur_px: 1, sharp: true };
const photo = new File(["x"], "slab.jpg", { type: "image/jpeg" });
const ok = (data: unknown) =>
  ({ ok: true, status: 200, statusText: "OK", json: async () => data, blob: async () => new Blob(["p"]) }) as unknown as Response;

/** fetch answers when the test says so. */
let release: (() => void)[] = [];
let detect: unknown = FOUND;

beforeEach(() => {
  release = [];
  detect = FOUND;
  URL.createObjectURL = vi.fn(() => "blob:x");
  URL.revokeObjectURL = vi.fn();
  vi.stubGlobal(
    "fetch",
    vi.fn((url: string) =>
      new Promise<Response>((resolve) => {
        const answer = () => resolve(ok(url.endsWith("/detect") ? detect : {}));
        if (detect === "hang") release.push(answer);
        else answer();
      }),
    ),
  );
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("useTileScan", () => {
  it("does not wait for ever on the server: a slow detection opens the corners by hand", async () => {
    vi.useFakeTimers();
    detect = "hang";
    const { result } = renderHook(() => useTileScan(() => {}));
    let done: Promise<void> = Promise.resolve();
    act(() => {
      done = result.current.choose(photo);
    });
    expect(result.current.step).toBe("finding");
    await act(async () => {
      await vi.advanceTimersByTimeAsync(SCAN_TIMEOUT_MS + 10);
      await done;
    });
    expect(result.current.step).toBe("adjust");
    expect(result.current.found).toBe(false);
    expect(result.current.error).toBe("The server took too long to find the tile. Drag the corners onto it.");
  });

  it("forgets an answer that comes after the scan was closed", async () => {
    detect = "hang";
    const { result } = renderHook(() => useTileScan(() => {}));
    let offered: Promise<void> = Promise.resolve();
    act(() => {
      offered = result.current.offer(photo);
    });
    act(() => result.current.close()); // the form moved on (a save, another tile)
    detect = FOUND;
    await act(async () => {
      release.forEach((r) => r());
      await offered;
    });
    expect(result.current.step).toBe("closed");
  });

  it("does not reopen when the seller cancels while the photo is being taken", async () => {
    const { result } = renderHook(() => useTileScan(() => {}));
    let resolveShot: (f: File) => void = () => {};
    let shooting: Promise<void> = Promise.resolve();
    act(() => result.current.openCamera());
    act(() => {
      shooting = result.current.shoot(() => new Promise<File>((r) => (resolveShot = r)));
    });
    act(() => result.current.close());
    await act(async () => {
      resolveShot(photo);
      await shooting;
    });
    expect(result.current.step).toBe("closed");
  });

  it("says so when the photo could not be taken", async () => {
    const { result } = renderHook(() => useTileScan(() => {}));
    act(() => result.current.openCamera());
    await act(async () => {
      await result.current.shoot(async () => {
        throw new Error("The photo could not be taken.");
      });
    });
    expect(result.current.step).toBe("camera");
    expect(result.current.error).toBe("The photo could not be taken.");
  });

  it("sends no corners for the whole photo: it is uploaded as before, not stretched", async () => {
    const done = vi.fn((r: ScanResult) => r);
    const { result } = renderHook(() => useTileScan(done));
    await act(async () => {
      await result.current.choose(photo);
    });
    act(() => result.current.wholePhoto());
    await act(async () => {
      await result.current.confirm();
    });
    expect(done).toHaveBeenCalledTimes(1);
    expect(done.mock.calls[0][0].corners).toBeNull();
  });
});
