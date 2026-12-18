/**
 * A view must follow what it shows. Two places kept a copy taken once:
 *
 * - the room view kept the first room it was opened with, so the admin's "Open" on a
 *   second room went on showing the first;
 * - the catalogue was read once at the start, so the next person to sign in on the same
 *   phone saw the last person's tiles.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { AuthProvider } from "../auth";

const ROOM_A = "aaaaaaaaaaaaaaaa";
const ROOM_B = "bbbbbbbbbbbbbbbb";

const admin = {
  id: "u1", email: "admin@example.com", role: "admin" as const, display_name: "Ad", shop_name: "",
  is_active: true, created_at: "2026-01-01T00:00:00+00:00", last_login_at: null,
};

const tile = {
  id: "cccccccccccccccc", name: "Aqua", image_url: "/files/marbles/c.jpg", width_mm: 600, height_mm: 600,
  finish: "polished", surfaces: ["floor", "wall"], owner_id: "u1", thickness_mm: 20, overhang_mm: 20,
  edge_profile: "square",
};
/** The next person to sign in on the same phone, and their one tile. */
const next = { ...admin, id: "u2", email: "next@example.com", role: "seller" as const };
const theirs = { ...tile, id: "dddddddddddddddd", name: "Basalt", owner_id: "u2" };

const room = (id: string) => ({
  id, image_url: `/files/rooms/${id}.jpg`, width: 800, height: 600,
  scan: {
    status: "ok",
    surfaces: [{
      id: "wall-1", kind: "wall", label: "Wall 1", group: null, quad: [[0, 0], [10, 0], [10, 10], [0, 10]],
      width_mm: 1000, height_mm: 1000, offset_mm: [0, 0], splits: [], parts: {},
    }],
  },
});

interface Call { url: string; method: string }
let calls: Call[] = [];
let signedIn: typeof admin | typeof next | null = admin;

const reply = (data: unknown, status = 200) =>
  ({ ok: status < 400, status, statusText: "OK", json: async () => data }) as unknown as Response;

beforeEach(() => {
  calls = [];
  signedIn = admin;
  window.location.hash = "";
  URL.createObjectURL = vi.fn(() => "blob:preview");
  URL.revokeObjectURL = vi.fn();
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    calls.push({ url, method });
    if (url.startsWith("/api/auth/me")) return signedIn ? reply(signedIn) : reply({ detail: "sign in first" }, 401);
    if (url === "/api/auth/logout") {
      signedIn = null;
      return reply({ ok: true });
    }
    if (url === "/api/auth/login") {
      signedIn = next;
      return reply(next);
    }
    if (url === "/api/marbles") {
      return signedIn ? reply(signedIn === admin ? [tile] : [theirs]) : reply({ detail: "sign in first" }, 401);
    }
    const m = url.match(/^\/api\/rooms\/([0-9a-f]{16})$/);
    if (m) return reply(room(m[1]));
    if (url.endsWith("/compose")) return reply({ image_url: "/files/renders/r.jpg" });
    if (url.startsWith("/api/admin/benchmark/")) {
      return reply({ in_benchmark: false, frozen_at: null, hand_surfaces: null, rooms: 0, changed_since: false });
    }
    return reply([]);
  }));
});

afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

const composed = (id: string) => calls.some((c) => c.method === "POST" && c.url === `/api/rooms/${id}/compose`);

async function go(hash: string) {
  window.location.hash = hash;
  window.dispatchEvent(new HashChangeEvent("hashchange"));
}

describe("a view follows what it shows", () => {
  it("opens the second room, not the first again", async () => {
    window.location.hash = `#room=${ROOM_A}&kind=wall`;
    render(<AuthProvider><App /></AuthProvider>);
    await waitFor(() => expect(composed(ROOM_A)).toBe(true));

    // back to the admin's page, and "Open" on another room
    await go("#admin");
    calls = [];
    await go(`#room=${ROOM_B}&kind=wall`);
    await waitFor(() => expect(composed(ROOM_B)).toBe(true));
    expect(composed(ROOM_A)).toBe(false);
    await waitFor(() => expect(window.location.hash.startsWith(`#room=${ROOM_B}&kind=wall`)).toBe(true));
  });

  it("reopens a room that was opened before", async () => {
    window.location.hash = `#room=${ROOM_A}&kind=wall`;
    render(<AuthProvider><App /></AuthProvider>);
    await waitFor(() => expect(composed(ROOM_A)).toBe(true));
    await go(`#room=${ROOM_B}&kind=wall`);
    await waitFor(() => expect(composed(ROOM_B)).toBe(true));
    calls = [];
    await go(`#room=${ROOM_A}&kind=wall`);
    await waitFor(() => expect(composed(ROOM_A)).toBe(true));
  });

  it("reads the catalogue again when the signed-in person changes", async () => {
    render(<AuthProvider><App /></AuthProvider>);
    const bar = await screen.findByRole("banner");
    const menu = await within(bar).findByRole("button", { name: "Account menu" });
    // the way out is in the account menu
    const out = {
      click: async () => {
        await userEvent.click(menu);
        await userEvent.click(await within(bar).findByRole("button", { name: "Sign out" }));
      },
    };
    await userEvent.click(await screen.findByRole("button", { name: "Try our products in your room" }));
    expect(await screen.findByText("Aqua")).toBeInTheDocument();

    await out.click();
    await screen.findByRole("heading", { name: /Experience Every Tile Before You Buy/ });
    expect(screen.queryByText("Aqua")).toBeNull();

    // the next person signs in on the same phone: their tiles, none of the last person's
    calls = [];
    await userEvent.click(screen.getByRole("link", { name: "Login" }));
    await screen.findByRole("heading", { name: "Login to continue" });
    await userEvent.type(screen.getByLabelText(/Email Address/), "next@example.com");
    await userEvent.type(screen.getByLabelText(/^Password/), "a long enough password");
    await userEvent.click(screen.getByRole("button", { name: "Login" }));
    // signing in starts at the first screen again: the tiles are one step on
    await userEvent.click(await screen.findByRole("button", { name: "Try our products in your room" }));
    expect(await screen.findByText("Basalt")).toBeInTheDocument();
    expect(screen.queryByText("Aqua")).toBeNull();
    expect(calls.some((c) => c.url === "/api/marbles")).toBe(true);
  });
});
