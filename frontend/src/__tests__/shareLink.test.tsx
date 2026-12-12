/**
 * A seller's share link: the room link with a token (`#room=…&share=…`). Whoever opens
 * it, signed in or not, sees that room with the seller's tiles laid on it; without the
 * token (or with a token nobody issued) it is the room link it always was, and a tile
 * the person cannot see is "a tile we can't see".
 *
 * The requests are the only thing mocked; the server's side is `backend/tests/test_share.py`.
 */
import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { AuthProvider } from "../auth";
import { roomLink, type StoredLayer } from "../lib/restore";

const ROOM = "aaaaaaaaaaaaaaaa";
const TOKEN = "Tok_en-0123456789abcdefghijklmnopqrstuvwxyz";
const NOTICE = /This room link needs a tile we can't see/;

const shared = {
  id: "cccccccccccccccc", name: "Seller's Aqua", image_url: "/files/marbles/c.jpg", width_mm: 600, height_mm: 600,
  finish: "polished", surfaces: ["floor", "wall"], source: "seller", owner_id: null, thickness_mm: 20,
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

const look = { layout: "straight", grout_mm: 2, grout_color: "#d8d4cc", rotation_deg: 0 } as const;
const layers: StoredLayer[] = [{ k: "wall", p: shared.id, t: "all", l: look }];

interface Call { url: string; method: string; body?: string }
let calls: Call[] = [];
/** The shares the "browser" holds (the server's cookie). */
let held: string[] = [];

const reply = (data: unknown, status = 200) =>
  ({ ok: status < 400, status, statusText: status < 400 ? "OK" : "Not Found", json: async () => data }) as unknown as Response;

beforeEach(() => {
  calls = [];
  held = [];
  window.location.hash = "";
  URL.createObjectURL = vi.fn(() => "blob:preview");
  URL.revokeObjectURL = vi.fn();
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    calls.push({ url, method, body: typeof init?.body === "string" ? init.body : undefined });
    if (url === "/api/auth/me") return reply({ detail: "sign in first" }, 401);
    if (url === "/api/marbles") return reply([]); // a visitor: no tiles of their own
    if (url === "/api/shares/open" && method === "POST") {
      const { token } = JSON.parse(String(init?.body));
      if (token !== TOKEN) return reply({ detail: "no such share" }, 404);
      held.push(token);
      return reply({ room_id: ROOM, products: [shared] });
    }
    if (url === `/api/rooms/${ROOM}/shared`) return reply(held.includes(TOKEN) ? [shared] : []);
    if (url === `/api/rooms/${ROOM}`) return reply(room);
    if (url.endsWith("/compose")) {
      const { layers: sent } = JSON.parse(String(init?.body));
      return sent.every((l: { marble_id: string }) => held.includes(TOKEN) && l.marble_id === shared.id)
        ? reply({ image_url: "/files/renders/r.jpg" })
        : reply({ detail: "no such product" }, 404);
    }
    return reply([]);
  }));
});

afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

async function openAt(hash: string) {
  window.location.hash = hash;
  await new Promise((r) => setTimeout(r, 0));
  render(<AuthProvider><App /></AuthProvider>);
}

const composedWith = (id: string) =>
  calls.some((c) => c.method === "POST" && c.url === `/api/rooms/${ROOM}/compose` && c.body?.includes(`"marble_id":"${id}"`));
const index = (url: string, method = "GET") => calls.findIndex((c) => c.url === url && c.method === method);

describe("a seller's share link", () => {
  it("opens the room with the seller's tile for a visitor", async () => {
    await openAt(roomLink(ROOM, "wall", layers, true, TOKEN));
    await waitFor(() => expect(composedWith(shared.id)).toBe(true));
    // the token was handed over before the room's shared tiles were asked for
    expect(index("/api/shares/open", "POST")).toBeGreaterThanOrEqual(0);
    expect(index("/api/shares/open", "POST")).toBeLessThan(index(`/api/rooms/${ROOM}/shared`));
    expect(JSON.parse(calls[index("/api/shares/open", "POST")].body!)).toEqual({ token: TOKEN });
    expect(screen.queryByText(NOTICE)).toBeNull();
    // the tile is in the room view's tray
    expect((await screen.findAllByText("Seller's Aqua")).length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: /Back to products/ })).toBeInTheDocument();
  });

  it("reopens after a reload whose link lost the token: the browser still holds the share", async () => {
    held = [TOKEN];
    await openAt(roomLink(ROOM, "wall", layers));
    await waitFor(() => expect(composedWith(shared.id)).toBe(true));
    expect(index("/api/shares/open", "POST")).toBe(-1);
    expect(screen.queryByText(NOTICE)).toBeNull();
  });

  it("is an ordinary room link with a token nobody issued", async () => {
    await openAt(roomLink(ROOM, "wall", layers, true, "Forged_0123456789abcdefghijklmnopqrstuvwxy"));
    expect(await screen.findByText(NOTICE)).toBeInTheDocument();
    expect(calls.some((c) => c.url.endsWith("/compose"))).toBe(false);
  });

  it("is an ordinary room link without a token", async () => {
    await openAt(roomLink(ROOM, "wall", layers));
    expect(await screen.findByText(NOTICE)).toBeInTheDocument();
    expect(index("/api/shares/open", "POST")).toBe(-1);
    expect(calls.some((c) => c.url.endsWith("/compose"))).toBe(false);
  });
});
