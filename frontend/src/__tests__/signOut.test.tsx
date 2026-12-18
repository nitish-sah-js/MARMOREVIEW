/**
 * Signing out must leave nothing of the seller on screen.
 *
 * The seller showed a customer a room with a product of theirs, signed out and handed
 * over the phone: the room, the product and the editor stayed on screen (the app's state
 * was the seller's), and the next compose answered 404 "no such product". Signed out, the
 * page is the sign-in page; whenever the signed-in person changes, the room view starts
 * clean.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Marble, Room, Scan } from "../api";
import { App } from "../App";
import { AuthProvider } from "../auth";
import { initialShell, shellReducer } from "../lib/shell";

const ROOM = "aaaaaaaaaaaaaaaa";

const sellerAccount = {
  id: "u1", email: "seller@example.com", role: "seller" as const, display_name: "S", shop_name: "",
  is_active: true, created_at: "2026-01-01T00:00:00+00:00", last_login_at: null,
};

const privateTile = {
  id: "cccccccccccccccc", name: "Private Aqua", image_url: "/files/marbles/c.jpg", width_mm: 600, height_mm: 600,
  finish: "polished", surfaces: ["floor", "wall"], owner_id: "u1", thickness_mm: 20,
  overhang_mm: 20, edge_profile: "square",
};

const room = {
  id: ROOM, image_url: `/files/rooms/${ROOM}.jpg`, width: 800, height: 600,
  scan: {
    status: "ok",
    surfaces: [{
      id: "wall-1", kind: "wall", label: "Wall 1", group: null, quad: [[0, 0], [10, 0], [10, 10], [0, 10]],
      width_mm: 1000, height_mm: 1000, offset_mm: [0, 0], splits: [], parts: {},
    }],
  },
};

interface Call { url: string; method: string }
let calls: Call[] = [];
let signedIn = true;

const reply = (data: unknown, status = 200) =>
  ({ ok: status < 400, status, statusText: "OK", json: async () => data }) as unknown as Response;

beforeEach(() => {
  calls = [];
  signedIn = true;
  window.location.hash = "";
  URL.createObjectURL = vi.fn(() => "blob:preview");
  URL.revokeObjectURL = vi.fn();
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    calls.push({ url, method });
    if (url === "/api/auth/me") return signedIn ? reply(sellerAccount) : reply({ detail: "sign in first" }, 401);
    if (url === "/api/auth/logout") {
      signedIn = false;
      return reply({ ok: true });
    }
    if (url === "/api/marbles") return signedIn ? reply([privateTile]) : reply({ detail: "sign in first" }, 401);
    if (url === `/api/rooms/${ROOM}`) return reply(room);
    if (url.endsWith("/compose")) {
      return signedIn ? reply({ image_url: "/files/renders/r.jpg" }) : reply({ detail: "no such product" }, 404);
    }
    return reply([]);
  }));
});

afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

describe("signing out", () => {
  it("returns to the home page: no room, no tile, no notice", async () => {
    window.location.hash = `#room=${ROOM}&kind=wall`;
    await new Promise((r) => setTimeout(r, 0));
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
    // the seller's room is open with their private tile
    await waitFor(() => expect(calls.some((c) => c.url === `/api/rooms/${ROOM}/compose`)).toBe(true));
    expect(screen.getByRole("button", { name: /Back to products/ })).toBeInTheDocument();
    expect(screen.getAllByText("Private Aqua").length).toBeGreaterThan(0);

    calls = [];
    await out.click();
    await screen.findByRole("heading", { name: /Experience Every Tile Before You Buy/ });
    await waitFor(() => expect(screen.queryByRole("button", { name: /Back to products/ })).toBeNull());
    await waitFor(() => expect(screen.queryByText("Private Aqua")).toBeNull());
    // nothing is asked for the visitor, and nothing composes the seller's room
    await new Promise((r) => setTimeout(r, 400)); // past the compose delay
    expect(calls.map((c) => c.url)).toEqual(["/api/auth/logout"]);
    expect(screen.queryByText(/no such product/)).toBeNull();
    expect(screen.queryByText(/room link/)).toBeNull();
    expect(window.location.hash).toBe("");
  });

  it("keeps a room opened from a link while the page asked who is signed in", async () => {
    window.location.hash = `#room=${ROOM}&kind=wall`;
    await new Promise((r) => setTimeout(r, 0));
    render(<AuthProvider><App /></AuthProvider>);
    await within(await screen.findByRole("banner")).findByRole("button", { name: "Account menu" });
    await waitFor(() => expect(calls.some((c) => c.url === `/api/rooms/${ROOM}/compose`)).toBe(true));
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.getByRole("button", { name: /Back to products/ })).toBeInTheDocument();
  });
});

describe("the app's state when the signed-in person changes", () => {
  const tile = { id: "m1", name: "Carrara", surfaces: ["floor", "wall"] } as unknown as Marble;
  const scan = { status: "ok", surfaces: [] } as unknown as Scan;
  const aRoom = { id: ROOM, image_url: "", width: 800, height: 600, scan } as Room;

  it("drops the pick, the room and the editor, and keeps the page", () => {
    let state = initialShell("#seller");
    state = shellReducer(state, { type: "catalogueKind", kind: "wall" });
    state = shellReducer(state, { type: "restore", room: aRoom, layers: [], product: tile, kind: "wall" });
    state = shellReducer(state, { type: "fix", room: aRoom, kind: "wall" });
    state = shellReducer(state, { type: "fixDone", scan, roomId: ROOM, kind: "wall" });
    state = shellReducer(state, { type: "fix", room: aRoom, kind: "wall" });
    expect(state.picked && state.restore && state.fixing && state.scanPatch).toBeTruthy();

    const after = shellReducer(state, { type: "signedInChanged" });
    expect(after).toEqual({ ...initialShell("#seller"), catalogueKind: "wall" });
  });
});
