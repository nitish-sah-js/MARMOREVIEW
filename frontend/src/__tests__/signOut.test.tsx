/**
 * Signing out must leave the customer page empty.
 *
 * The seller showed a customer a room with a private product of theirs, signed out and
 * handed over the phone: the room, the product and the editor stayed on screen (the
 * app's state was the seller's), and the next compose answered 404 "no such product".
 * Whenever the signed-in person changes, the customer side starts clean.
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
  finish: "polished", surfaces: ["floor", "wall"], source: "seller", owner_id: "u1", thickness_mm: 20,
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
    if (url === "/api/marbles") return reply(signedIn ? [privateTile] : []);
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
  it("returns to an empty customer page: no room, no tile, no notice", async () => {
    window.location.hash = `#room=${ROOM}&kind=wall`;
    await new Promise((r) => setTimeout(r, 0));
    render(<AuthProvider><App /></AuthProvider>);
    const bar = await screen.findByRole("banner");
    const out = await within(bar).findByRole("button", { name: "Sign out" });
    // the seller's room is open with their private tile
    await waitFor(() => expect(calls.some((c) => c.url === `/api/rooms/${ROOM}/compose`)).toBe(true));
    expect(screen.getByRole("button", { name: /Back to products/ })).toBeInTheDocument();
    expect(screen.getAllByText("Private Aqua").length).toBeGreaterThan(0);

    calls = [];
    await userEvent.click(out);
    await within(bar).findByRole("link", { name: "Sign in" });
    await waitFor(() => expect(screen.queryByRole("button", { name: /Back to products/ })).toBeNull());
    await waitFor(() => expect(screen.queryByText("Private Aqua")).toBeNull());
    // the catalogue was read again for the visitor, and nothing composes the seller's room
    await waitFor(() => expect(calls.some((c) => c.url === "/api/marbles")).toBe(true));
    await new Promise((r) => setTimeout(r, 400)); // past the compose delay
    expect(calls.some((c) => c.url.endsWith("/compose"))).toBe(false);
    expect(screen.queryByText(/no such product/)).toBeNull();
    expect(screen.queryByText(/room link/)).toBeNull();
    expect(window.location.hash).toBe("");
  });

  it("keeps a room opened from a link while the page asked who is signed in", async () => {
    window.location.hash = `#room=${ROOM}&kind=wall`;
    await new Promise((r) => setTimeout(r, 0));
    render(<AuthProvider><App /></AuthProvider>);
    await within(await screen.findByRole("banner")).findByRole("button", { name: "Sign out" });
    await waitFor(() => expect(calls.some((c) => c.url === `/api/rooms/${ROOM}/compose`)).toBe(true));
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.getByRole("button", { name: /Back to products/ })).toBeInTheDocument();
  });
});

describe("the app's state when the signed-in person changes", () => {
  const tile = { id: "m1", name: "Carrara", surfaces: ["floor", "wall"] } as unknown as Marble;
  const scan = { status: "ok", surfaces: [] } as unknown as Scan;
  const aRoom = { id: ROOM, image_url: "", width: 800, height: 600, scan } as Room;

  it("drops the pick, the room, the editor and the shared tiles, and keeps the page", () => {
    let state = initialShell("");
    state = shellReducer(state, { type: "catalogueKind", kind: "wall" });
    state = shellReducer(state, {
      type: "restore", room: aRoom, layers: [], product: tile, kind: "wall", shared: [tile], share: "t".repeat(43),
    });
    state = shellReducer(state, { type: "fix", room: aRoom, kind: "wall" });
    state = shellReducer(state, { type: "fixDone", scan, roomId: ROOM, kind: "wall" });
    state = shellReducer(state, { type: "fix", room: aRoom, kind: "wall" });
    state = shellReducer(state, { type: "ownTile", open: true });
    expect(state.picked && state.restore && state.fixing && state.scanPatch).toBeTruthy();
    expect(state.restore?.share).toBe("t".repeat(43));

    const after = shellReducer(state, { type: "signedInChanged" });
    expect(after).toEqual({ ...initialShell(""), catalogueKind: "wall" });
    expect(after.shared).toEqual([]);
  });

  it("keeps the shared tiles of a link only on that link's room", () => {
    const withShare = shellReducer(initialShell(""), {
      type: "restore", room: aRoom, layers: [], product: tile, kind: "wall", shared: [tile],
    });
    expect(withShare.shared).toEqual([tile]);
    expect(shellReducer(withShare, { type: "pick", product: tile, kind: "floor" }).shared).toEqual([tile]);
    const another = shellReducer(withShare, { type: "restore", room: { ...aRoom, id: "b".repeat(16) }, layers: [], product: tile, kind: "wall" });
    expect(another.shared).toEqual([]);
    expect(shellReducer(withShare, { type: "roomDeleted", id: ROOM }).shared).toEqual([]);
  });
});
