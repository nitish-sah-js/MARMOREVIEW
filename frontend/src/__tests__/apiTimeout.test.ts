/**
 * A request that never answers: a stalled upload on mobile data used to leave "Saving…" on
 * screen for ever. Every call now gives up after its time and says so in a plain sentence;
 * an upload (a form with a file) is given longer than an ordinary call.
 *
 * The requests are the only thing mocked.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { api, ApiError } from "../api";
import { CALL_TIMEOUT_MS, SLOW_ANSWER, SLOW_UPLOAD, UPLOAD_TIMEOUT_MS, call } from "../api/client";

/** The signals the requests were sent with. */
let signals: AbortSignal[] = [];

/** fetch that never answers (unless its signal is aborted, as a browser's does). */
function hang() {
  vi.stubGlobal(
    "fetch",
    vi.fn(
      (_url: string, init?: RequestInit) =>
        new Promise<Response>((_, reject) => {
          const signal = init?.signal as AbortSignal;
          signals.push(signal);
          signal.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
        }),
    ),
  );
}

beforeEach(() => {
  signals = [];
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("a request that takes too long", () => {
  it("gives up an ordinary call after its time, in a plain sentence", async () => {
    hang();
    const answer = api.listMarbles();
    const failed = expect(answer).rejects.toMatchObject({ status: 0, message: SLOW_ANSWER });
    await vi.advanceTimersByTimeAsync(CALL_TIMEOUT_MS + 1);
    await failed;
    expect(signals[0].aborted).toBe(true); // the connection is let go too
  });

  it("gives an upload longer, then says the upload did not finish", async () => {
    hang();
    const form = new FormData();
    form.append("image", new Blob(["x"]), "tile.jpg");
    let settled = false;
    const answer = api.createMarble(form).finally(() => (settled = true));
    const failed = expect(answer).rejects.toMatchObject({ status: 0, message: SLOW_UPLOAD });

    await vi.advanceTimersByTimeAsync(CALL_TIMEOUT_MS + 1);
    expect(settled).toBe(false); // an ordinary call's time is not an upload's
    await vi.advanceTimersByTimeAsync(UPLOAD_TIMEOUT_MS - CALL_TIMEOUT_MS);
    await failed;
  });

  it("gives up a room's upload (a form) only after the upload's time", async () => {
    hang();
    const answer = api.createRoom(new FormData());
    const failed = expect(answer).rejects.toBeInstanceOf(ApiError);
    await vi.advanceTimersByTimeAsync(UPLOAD_TIMEOUT_MS + 1);
    await failed;
    await expect(answer).rejects.toMatchObject({ message: SLOW_UPLOAD });
  });

  it("takes a time of its own when the call names one", async () => {
    hang();
    const answer = call("/api/marbles", { timeoutMs: 1_000 });
    const failed = expect(answer).rejects.toMatchObject({ message: SLOW_ANSWER });
    await vi.advanceTimersByTimeAsync(1_001);
    await failed;
  });

  it("gives up even where the browser does not honour the abort", async () => {
    vi.stubGlobal("fetch", vi.fn(() => new Promise<Response>(() => {})));
    const answer = api.listMarbles();
    const failed = expect(answer).rejects.toMatchObject({ message: SLOW_ANSWER });
    await vi.advanceTimersByTimeAsync(CALL_TIMEOUT_MS + 1);
    await failed;
  });

  it("gives up an answer whose body stalls halfway", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({ ok: true, status: 200, statusText: "OK", json: () => new Promise(() => {}) }) as unknown as Response),
    );
    const answer = api.listMarbles();
    const failed = expect(answer).rejects.toMatchObject({ message: SLOW_ANSWER });
    await vi.advanceTimersByTimeAsync(CALL_TIMEOUT_MS + 1);
    await failed;
  });
});

describe("what stays as it was", () => {
  it("an answer in time is the answer, and no timer is left behind", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => ({ ok: true, status: 200, statusText: "OK", json: async () => [] }) as unknown as Response),
    );
    await expect(api.listMarbles()).resolves.toEqual([]);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("a server that cannot be reached still says so", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => {
      throw new TypeError("Failed to fetch");
    }));
    await expect(api.listMarbles()).rejects.toMatchObject({ status: 0, message: "Cannot reach the server." });
  });

  it("a caller that cancels gets its own abort back, not a failure to report", async () => {
    hang();
    const stop = new AbortController();
    const answer = call("/api/marbles", { signal: stop.signal });
    stop.abort();
    await expect(answer).rejects.toMatchObject({ name: "AbortError" });
  });
});
