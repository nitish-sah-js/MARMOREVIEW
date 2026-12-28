/**
 * The admin's rooms: who uploaded some, then one seller's own: what was laid on each, its
 * last finished picture, whether it is a preset; fifty at a time; the tick that saves a
 * room as correct; a room made a preset every seller has; and the tiles tried on the most
 * rooms.
 */
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { Admin } from "../pages/Admin";

interface Call { url: string; method: string; body?: unknown }
let calls: Call[] = [];
let total = 1;
let first: Record<string, unknown> = {}; // what is different about the first room
let refuse: string | null = null; // the server's reason not to save

const reply = (data: unknown) => ({ ok: true, status: 200, statusText: "OK", json: async () => data }) as unknown as Response;

const room = (n: number, more: Record<string, unknown> = {}) => ({
  id: `room${String(n).padStart(12, "0")}`, image_url: `/files/rooms/${n}.jpg`, width: 800, height: 600,
  created_at: "2026-11-29T10:00:00+00:00", owner_id: "u2", seller: "Stone House", preset: "none", preset_name: "",
  tiles: [], last_render_url: null, scan_status: "ok", surfaces: 3, hand_surfaces: 0, fixes: 0,
  in_benchmark: false, changed_since: false, held_out: false, ...more,
});
const people = [
  { owner_id: "u2", seller: "Stone House", email: "stone@example.com", rooms: 60, saved: 10, changed: 2, last_at: "2026-12-26T10:00:00+00:00" },
  { owner_id: "u3", seller: "ana@example.com", email: "ana@example.com", rooms: 1, saved: 0, changed: 0, last_at: "2026-12-20T10:00:00+00:00" },
];
const ROOMS = "/api/admin/rooms?seller_id=u2";
const page = (from: number, to: number) => Array.from({ length: to - from }, (_, i) => room(from + i));

beforeEach(() => {
  calls = [];
  total = 1;
  first = {};
  refuse = null;
  window.location.hash = "#admin=u2";
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    calls.push({ url, method, body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined });
    if (url === "/api/admin/room-sellers") return reply(people);
    if (url.startsWith("/api/admin/benchmark/")) {
      if (refuse) return { ok: false, status: 409, statusText: "Conflict", json: async () => ({ detail: refuse }) } as unknown as Response;
      return reply({ in_benchmark: method === "POST", frozen_at: null, hand_surfaces: null, rooms: 1, changed_since: false });
    }
    if (url === ROOMS && total === 1) {
      return reply({ total, benchmark_rooms: 0, rooms: [room(0, {
        tiles: [{ surface: "floor", name: "White" }, { surface: "floor", name: "Grey" }, { surface: "wall", name: "White" }],
        last_render_url: "/files/renders/room000000000000/last.jpg", preset: "shared", preset_name: "Showroom kitchen", ...first,
      })] });
    }
    if (url === ROOMS) return reply({ total, benchmark_rooms: 0, rooms: page(0, 50) });
    if (url === `${ROOMS}&offset=50`) return reply({ total, benchmark_rooms: 0, rooms: page(50, total) });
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
  window.location.hash = "";
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const cards = () => screen.getAllByRole("img", { name: /^Room / });

describe("the admin's rooms", () => {
  it("starts with who uploaded rooms, and asks for no room yet", async () => {
    window.location.hash = "#admin";
    render(<Admin />);
    const name = await screen.findByRole("link", { name: /^Stone House/ });
    expect(name).toHaveTextContent("stone@example.com");
    expect(name).toHaveTextContent("60 rooms · 10 ticked · 2 to tick again");
    expect(name).toHaveAttribute("href", "#admin=u2");
    // an email that is the name is said once
    expect(within(screen.getByRole("link", { name: /^ana@example.com/ })).getAllByText("ana@example.com")).toHaveLength(1);
    expect(screen.getByRole("heading", { name: "Rooms (61)" })).toBeInTheDocument();
    expect(screen.queryByRole("img", { name: /^Room / })).toBeNull();
    expect(calls.filter((c) => c.url.startsWith("/api/admin/rooms"))).toEqual([]);
  });

  it("shows a seller's rooms once their name is opened, and the names again on the way back", async () => {
    window.location.hash = "#admin";
    render(<Admin />);
    await screen.findByRole("link", { name: /^Stone House/ });
    act(() => { window.location.hash = "#admin=u2"; });
    expect(await screen.findByRole("img", { name: /^Room / })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /^Stone House \(1 room, 10 ticked\)/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "← All sellers" })).toHaveAttribute("href", "#admin");
    act(() => { window.location.hash = "#admin"; });
    expect(await screen.findByRole("link", { name: /^Stone House/ })).toBeInTheDocument();
    expect(screen.queryByRole("img", { name: /^Room / })).toBeNull();
  });

  it("says what was laid on a room, its last picture and that it is a preset", async () => {
    render(<Admin />);
    const card = (await screen.findByRole("img", { name: /^Room / })).closest("figure")!;
    expect(within(card).getByText("Floor: White, Grey · Wall: White")).toBeInTheDocument();
    expect(within(card).getByText("Demo room: Showroom kitchen")).toBeInTheDocument();
    expect(within(card).getByRole("link", { name: "Last picture" })).toHaveAttribute(
      "href", "/files/renders/room000000000000/last.jpg");
  });

  const tick = () => screen.findByRole("button", { name: /^This room is correct/ });
  const saves = () => calls.filter((c) => c.url.startsWith("/api/admin/benchmark/")).map((c) => `${c.method} ${c.url}`);
  const ONE = "/api/admin/benchmark/room000000000000";

  it("ticks a room: saved as correct, green, and counted; and takes it out again", async () => {
    render(<Admin />);
    expect(await tick()).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByText("Not used for training")).toBeInTheDocument();

    await userEvent.click(await tick());
    await waitFor(async () => expect(await tick()).toHaveAttribute("aria-pressed", "true"));
    expect(await tick()).toHaveClass("on");
    expect(screen.getByText("Used for training")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /11 ticked/ })).toBeInTheDocument();

    await userEvent.click(await tick());
    await waitFor(async () => expect(await tick()).toHaveAttribute("aria-pressed", "false"));
    expect(screen.getByRole("heading", { name: /10 ticked/ })).toBeInTheDocument();
    expect(saves()).toEqual([`POST ${ONE}`, `DELETE ${ONE}`]);
  });

  it("saves a room fixed again since it was ticked, instead of taking it out", async () => {
    first = { in_benchmark: true, changed_since: true };
    render(<Admin />);
    expect(await tick()).toHaveClass("again");
    expect(await tick()).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(await tick());
    await waitFor(async () => expect(await tick()).toHaveClass("on"));
    expect(saves()).toEqual([`POST ${ONE}`]);
  });

  it("does not call a test room trained on", async () => {
    first = { in_benchmark: true, held_out: true };
    render(<Admin />);
    expect(await tick()).toHaveClass("on");
    expect(screen.getByText(/A test room: it judges the model, so it is never trained on/)).toBeInTheDocument();
    expect(screen.queryByText("Used for training")).toBeNull();
  });

  it("stays unticked and says why when the room cannot be saved", async () => {
    refuse = "this room has no surfaces to save";
    render(<Admin />);
    await userEvent.click(await tick());
    expect(await screen.findByRole("alert")).toHaveTextContent("this room has no surfaces to save");
    expect(await tick()).toHaveAttribute("aria-pressed", "false");
    expect(await tick()).toBeEnabled();
  });

  it("cannot tick a room that was not scanned", async () => {
    first = { scan_status: "unavailable", surfaces: 0 };
    render(<Admin />);
    expect(await tick()).toBeDisabled();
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
      [ROOMS, `${ROOMS}&offset=50`]);
  });

  it("makes a room a preset every seller has, under the name asked for", async () => {
    vi.spyOn(window, "prompt").mockReturnValue(" Showroom bathroom ");
    render(<Admin />);
    await userEvent.click(await screen.findByRole("button", { name: "Make this a demo room" }));

    await waitFor(() => expect(calls.find((c) => c.method === "POST")).toEqual(
      { url: "/api/admin/rooms/room000000000000/preset", method: "POST", body: { name: "Showroom bathroom" } }));
    // the list is read again: the preset is a room of its own
    await waitFor(() => expect(calls.filter((c) => c.url === ROOMS)).toHaveLength(2));
  });

  it("makes no preset without a name", async () => {
    vi.spyOn(window, "prompt").mockReturnValue(null);
    render(<Admin />);
    await userEvent.click(await screen.findByRole("button", { name: "Make this a demo room" }));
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
