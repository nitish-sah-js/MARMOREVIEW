/**
 * A room link that cannot be opened must say why, and go on saying it.
 *
 * The message was set and then wiped: the catalogue is read again when the sign-in
 * state arrives, and a successful read cleared every message, the link's too. The page
 * was left on an empty catalogue with no reason. The admin was hit hardest: with no
 * product of their own, "Open" on a room of the admin page opened nothing, though the
 * admin may lay any seller's product.
 *
 * The requests are the only thing mocked.
 */
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { AuthProvider } from "../auth";

const ROOM = "aaaaaaaaaaaaaaaa";
const NOTICE = /This room link needs a tile we can't see/;

const person = (role: "admin" | "seller") => ({
  id: "u1", email: `${role}@example.com`, role, display_name: "P", shop_name: "",
  is_active: true, created_at: "2026-01-01T00:00:00+00:00", last_login_at: null,
});

const tile = {
  id: "cccccccccccccccc", name: "Aqua", image_url: "/files/marbles/c.jpg", width_mm: 600, height_mm: 600,
  finish: "polished", surfaces: ["floor", "wall"], source: "seller", owner_id: "u2", thickness_mm: 20, overhang_mm: 20,
  edge_profile: "square",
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
let who: ReturnType<typeof person> | null = null;
let mine: (typeof tile)[] = [];
let everySellers: (typeof tile)[] = [];
/** Holds back the answer to the third read of the catalogue: the one made again once
 *  the signed-in person is known (after the start's own, and the link's). */
let rereadHeld: Promise<void> | null = null;

const reply = (data: unknown, status = 200) =>
  ({ ok: status < 400, status, statusText: "OK", json: async () => data }) as unknown as Response;

beforeEach(() => {
  calls = [];
  who = null;
  mine = [];
  everySellers = [];
  rereadHeld = null;
  window.location.hash = "";
  URL.createObjectURL = vi.fn(() => "blob:preview");
  URL.revokeObjectURL = vi.fn();
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const url = String(input);
    calls.push({ url, method: init?.method ?? "GET" });
    if (url === "/api/auth/me") return who ? reply(who) : reply({ detail: "sign in first" }, 401);
    if (url === "/api/marbles") {
      if (rereadHeld && count("/api/marbles") === 3) await rereadHeld;
      return reply(mine);
    }
    if (url === "/api/admin/marbles") {
      return who?.role === "admin" ? reply(everySellers) : reply({ detail: "admins only" }, who ? 403 : 401);
    }
    if (url === `/api/rooms/${ROOM}`) return reply(room);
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

/** The page loaded at this address: the address is set before the page exists, as in a
 *  browser (jsdom fires its `hashchange` a tick later: caught by the page, the link would
 *  be followed twice). */
async function openAt(hash: string) {
  window.location.hash = hash;
  await new Promise((r) => setTimeout(r, 0));
  render(<AuthProvider><App /></AuthProvider>);
}

const count = (url: string) => calls.filter((c) => c.url === url).length;
const composed = () => calls.some((c) => c.method === "POST" && c.url === `/api/rooms/${ROOM}/compose`);

/** Everything the page asks at the start has been answered: who is signed in, the
 *  catalogue (at the start and again once the person is known), the link's own reads. */
async function settled() {
  const bar = await screen.findByRole("banner");
  await within(bar).findByRole("button", { name: "Sign out" });
  await waitFor(() => expect(count("/api/marbles")).toBeGreaterThanOrEqual(3));
  await new Promise((r) => setTimeout(r, 0));
}

describe("a room link that cannot be opened", () => {
  it("says why, also after the catalogue is read again for the signed-in person", async () => {
    who = person("seller");
    let release!: () => void;
    rereadHeld = new Promise<void>((done) => (release = done));
    await openAt(`#room=${ROOM}&kind=wall`);
    await screen.findByText(NOTICE);
    // as in a browser: the catalogue's second read answers after the link has said why
    await waitFor(() => expect(count("/api/marbles")).toBe(3));
    await act(async () => {
      release();
      await new Promise((r) => setTimeout(r, 20));
    });
    expect(screen.getByText(NOTICE)).toBeInTheDocument();
    // a seller is not the admin: the admin's list is never asked for
    expect(count("/api/admin/marbles")).toBe(0);
  });

  it("stops saying it once a tile is picked", async () => {
    who = person("seller");
    mine = [tile]; // offered for floor and wall: the link asks for a countertop
    await openAt(`#room=${ROOM}&kind=countertop`);
    await settled();
    expect(screen.getByText(NOTICE)).toBeInTheDocument();
    const card = (await screen.findByText("Aqua")).closest("figure, .card, li, div") as HTMLElement;
    await userEvent.click(within(card).getByRole("button"));
    await waitFor(() => expect(screen.queryByText(NOTICE)).toBeNull());
  });
});

describe("the admin's Open on a room", () => {
  it("opens the room with a seller's tile when the admin has none of their own", async () => {
    who = person("admin");
    // the admin page's link names no kind: the tile's first one is taken (the room has a wall)
    everySellers = [{ ...tile, surfaces: ["wall", "floor"] }];
    await openAt(`#room=${ROOM}`);
    await waitFor(() => expect(composed()).toBe(true));
    expect(screen.queryByText(NOTICE)).toBeNull();
  });

  it("still says why when no seller has a tile either", async () => {
    who = person("admin");
    await openAt(`#room=${ROOM}`);
    await settled();
    expect(screen.getByText(NOTICE)).toBeInTheDocument();
    expect(composed()).toBe(false);
  });
});
