/**
 * The admin's rooms: whose each one is, what was laid on it, its last finished picture,
 * whether it is a preset; fifty at a time; a room made a preset every seller has; and
 * the tiles tried on the most rooms.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { Admin } from "../pages/Admin";

interface Call { url: string; method: string; body?: unknown }
let calls: Call[] = [];
let total = 1;

const reply = (data: unknown) => ({ ok: true, status: 200, statusText: "OK", json: async () => data }) as unknown as Response;

const room = (n: number, more: Record<string, unknown> = {}) => ({
  id: `room${String(n).padStart(12, "0")}`, image_url: `/files/rooms/${n}.jpg`, width: 800, height: 600,
  created_at: "2026-11-29T10:00:00+00:00", owner_id: "u2", seller: "Stone House", preset: "none", preset_name: "",
  tiles: [], last_render_url: null, scan_status: "ok", surfaces: 3, hand_surfaces: 0, fixes: 0,
  in_benchmark: false, changed_since: false, ...more,
});
const page = (from: number, to: number) => Array.from({ length: to - from }, (_, i) => room(from + i));

beforeEach(() => {
  calls = [];
  total = 1;
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    calls.push({ url, method, body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined });
    if (url === "/api/admin/rooms" && total === 1) {
      return reply({ total, benchmark_rooms: 0, rooms: [room(0, {
        tiles: [{ surface: "floor", name: "White" }, { surface: "floor", name: "Grey" }, { surface: "wall", name: "White" }],
        last_render_url: "/files/renders/room000000000000/last.jpg", preset: "shared", preset_name: "Showroom kitchen",
      })] });
    }
    if (url === "/api/admin/rooms") return reply({ total, benchmark_rooms: 0, rooms: page(0, 50) });
    if (url === "/api/admin/rooms?offset=50") return reply({ total, benchmark_rooms: 0, rooms: page(50, total) });
    if (url === "/api/admin/tile-use") {
      return reply([
        { marble_id: "m1", name: "White", seller: "Stone House", rooms: 12, last_at: "2026-12-01T10:00:00+00:00" },
        { marble_id: "m2", name: "Grey", seller: "Tile Yard", rooms: 1, last_at: "2026-12-01T10:00:00+00:00" },
      ]);
    }
    if (url === "/api/admin/training") return reply({ products: 0, photos: 0, edits: 0, sellers: [] });
    if (method === "POST") return reply({ id: "shared1", name: "x", shared: true });
    return reply([]);
  }));
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const cards = () => screen.getAllByRole("img", { name: /^Room / });

describe("the admin's rooms", () => {
  it("says whose a room is, what was laid on it, its last picture and that it is a preset", async () => {
    render(<Admin />);
    const card = (await screen.findByRole("img", { name: /^Room / })).closest("figure")!;
    expect(within(card).getByText("Stone House")).toBeInTheDocument();
    expect(within(card).getByText("Floor: White, Grey · Wall: White")).toBeInTheDocument();
    expect(within(card).getByText("Preset for every seller: Showroom kitchen")).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: "Last picture" })).toHaveAttribute(
      "href", "/files/renders/room000000000000/last.jpg");
  });

  it("shows fifty rooms, and more when asked", async () => {
    total = 60;
    render(<Admin />);
    await waitFor(() => expect(cards()).toHaveLength(50));
    expect(screen.getByText("50 of 60 rooms shown.")).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Show more" }));
    await waitFor(() => expect(cards()).toHaveLength(60));
    expect(screen.queryByRole("button", { name: "Show more" })).toBeNull();
    expect(calls.filter((c) => c.url.startsWith("/api/admin/rooms")).map((c) => c.url)).toEqual(
      ["/api/admin/rooms", "/api/admin/rooms?offset=50"]);
  });

  it("makes a room a preset every seller has, under the name asked for", async () => {
    vi.spyOn(window, "prompt").mockReturnValue(" Showroom bathroom ");
    render(<Admin />);
    await userEvent.click(await screen.findByRole("button", { name: "Make this a preset" }));

    await waitFor(() => expect(calls.find((c) => c.method === "POST")).toEqual(
      { url: "/api/admin/rooms/room000000000000/preset", method: "POST", body: { name: "Showroom bathroom" } }));
    // the list is read again: the preset is a room of its own
    await waitFor(() => expect(calls.filter((c) => c.url === "/api/admin/rooms")).toHaveLength(2));
  });

  it("makes no preset without a name", async () => {
    vi.spyOn(window, "prompt").mockReturnValue(null);
    render(<Admin />);
    await userEvent.click(await screen.findByRole("button", { name: "Make this a preset" }));
    expect(calls.filter((c) => c.method === "POST")).toEqual([]);
  });

  it("lists the tiles tried on the most rooms", async () => {
    render(<Admin />);
    const table = (await screen.findByRole("heading", { name: "Tiles tried" })).closest("section")!;
    await within(table).findByText("White");
    const rows = within(table).getAllByRole("row").map((r) => within(r).queryAllByRole("cell").map((c) => c.textContent));
    expect(rows.filter((r) => r.length)).toEqual([["White", "Stone House", "12"], ["Grey", "Tile Yard", "1"]]);
  });
});
