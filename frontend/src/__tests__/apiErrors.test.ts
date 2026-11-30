/**
 * What a failed request says: the server's own words where it has any, the field and
 * the reason for a value it refused, and the status line when the answer is not JSON.
 *
 * The requests are the only thing mocked.
 */
import { afterEach, describe, expect, it, vi } from "vitest";

import { api, detailMessage } from "../api";

function failWith(status: number, statusText: string, body: () => Promise<unknown>) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({ ok: false, status, statusText, json: body }) as unknown as Response),
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("a failed request", () => {
  it("names the field and the reason when a value is refused", async () => {
    failWith(422, "Unprocessable Entity", async () => ({
      detail: [{ type: "greater_than", loc: ["body", "width_mm"], msg: "Input should be greater than 0", input: 0 }],
    }));
    await expect(api.updateMarble("m1", { width_mm: 0 })).rejects.toMatchObject({
      status: 422,
      message: "width_mm: Input should be greater than 0",
    });
  });

  it("lists every refused value", async () => {
    failWith(422, "Unprocessable Entity", async () => ({
      detail: [
        { loc: ["body", "width_mm"], msg: "Input should be greater than 0" },
        { loc: ["body", "name"], msg: "Field required" },
      ],
    }));
    await expect(api.updateMarble("m1", {})).rejects.toMatchObject({
      message: "width_mm: Input should be greater than 0; name: Field required",
    });
  });

  it("keeps the server's own sentence", async () => {
    failWith(404, "Not Found", async () => ({ detail: "no such room" }));
    await expect(api.getRoom("r1")).rejects.toMatchObject({ status: 404, message: "no such room" });
  });

  it("falls back to the status line when the answer is not JSON", async () => {
    failWith(502, "Bad Gateway", async () => {
      throw new SyntaxError("Unexpected token <");
    });
    await expect(api.listMarbles()).rejects.toMatchObject({ status: 502, message: "502 Bad Gateway" });
  });

  it("falls back to the status line when the detail is neither a sentence nor a list of fields", async () => {
    failWith(500, "Internal Server Error", async () => ({ detail: { code: 7 } }));
    await expect(api.listMarbles()).rejects.toMatchObject({ status: 500, message: "500 Internal Server Error" });
  });
});

describe("detailMessage", () => {
  it("returns a sentence as it is", () => {
    expect(detailMessage("the current password is wrong")).toBe("the current password is wrong");
  });

  it("has nothing to say about an empty list or a missing detail", () => {
    expect(detailMessage([])).toBeNull();
    expect(detailMessage(undefined)).toBeNull();
    expect(detailMessage(null)).toBeNull();
  });

  it("gives the reason alone when the server names no field", () => {
    expect(detailMessage([{ loc: [], msg: "Value error" }])).toBe("Value error");
    expect(detailMessage([{ msg: "Value error" }])).toBe("Value error");
  });
});
