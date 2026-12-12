/**
 * The method each call is sent with must be the one the route answers to: a PUT sent
 * to a PATCH route is a 405, and the page only says "405 Method Not Allowed".
 *
 * The requests are the only thing mocked.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../api";

const fetchMock = vi.fn(
  async (_url: string, _init?: RequestInit) =>
    ({ ok: true, status: 200, statusText: "OK", json: async () => ({}) }) as unknown as Response,
);

beforeEach(() => {
  fetchMock.mockClear();
  vi.stubGlobal("fetch", fetchMock);
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("the calls that change part of an account", () => {
  it("changes the profile with PATCH", async () => {
    await api.updateProfile({ display_name: "A" });
    expect(fetchMock).toHaveBeenLastCalledWith("/api/auth/me", expect.objectContaining({ method: "PATCH" }));
  });

  it("changes a seller with PATCH", async () => {
    await api.updateSeller("s1", { is_active: false });
    expect(fetchMock).toHaveBeenLastCalledWith(
      "/api/admin/sellers/s1",
      expect.objectContaining({ method: "PATCH" }),
    );
  });

  it("sends what is changed as JSON", async () => {
    await api.updateProfile({ shop_name: "Stone & Co" });
    const init = fetchMock.mock.calls[0][1] as RequestInit;
    expect(init.body).toBe(JSON.stringify({ shop_name: "Stone & Co" }));
    expect(init.headers).toEqual({ "Content-Type": "application/json" });
  });
});
