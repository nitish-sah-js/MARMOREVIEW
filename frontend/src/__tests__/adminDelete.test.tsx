/**
 * The cross on the admin's cards: a room, a product, a saved photo and a line of the
 * history are deleted after "are you sure", and not without it.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { Admin } from "../pages/Admin";

interface Call { url: string; method: string }
let calls: Call[] = [];
let gone: string[] = [];

const reply = (data: unknown) => ({ ok: true, status: 200, statusText: "OK", json: async () => data }) as unknown as Response;

const ROOM = "aaaaaaaaaaaaaaaa";
const aRoom = {
  id: ROOM, image_url: `/files/rooms/${ROOM}.jpg`, width: 800, height: 600, created_at: "2026-11-29T10:00:00+00:00",
  scan_status: "ok", surfaces: 5, hand_surfaces: 2, fixes: 3, in_benchmark: true, changed_since: false,
};
const product = {
  id: "cccccccccccccccc", name: "Aqua", image_url: "/files/marbles/c.jpg", width_mm: 600, height_mm: 600,
  finish: "polished", surfaces: ["wall"], source: "seller", owner_id: "u2", seller: "ana@example.com",
};
const saved = { ...product, id: "dddddddddddddddd", name: "Slab photo", image_url: "/files/tiles/d.jpg" };
const edit = {
  id: "eeeeeeeeeeeeeeee", at: "2026-11-29T09:00:00+00:00", kind: "tile_saved", what: "Saved a tile", tile_id: null,
  image_url: null, details: {}, owner_id: "u2", seller: "ana@example.com",
};

beforeEach(() => {
  calls = [];
  gone = [];
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    calls.push({ url, method });
    if (method === "DELETE") {
      gone.push(url);
      return reply({ ok: true, in_benchmark: true });
    }
    const left = <T extends { id: string }>(rows: T[]) => rows.filter((r) => !gone.some((u) => u.endsWith(r.id)));
    if (url === "/api/admin/rooms") return reply({ rooms: left([aRoom]), total: left([aRoom]).length, benchmark_rooms: 1 });
    if (url.startsWith("/api/admin/marbles")) return reply(left([product]));
    if (url.startsWith("/api/admin/tiles")) return reply(left([saved]));
    if (url.startsWith("/api/admin/history")) return reply(left([edit]));
    if (url === "/api/admin/training") return reply({ products: 0, photos: 0, edits: 0, sellers: [] });
    return reply([]);
  }));
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const deletes = () => calls.filter((c) => c.method === "DELETE").map((c) => c.url);

describe("the admin's delete crosses", () => {
  it("deletes a room after asking, and says the benchmark keeps its copy", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(true);
    const onRoomDeleted = vi.fn();
    render(<Admin onRoomDeleted={onRoomDeleted} />);
    await userEvent.click(await screen.findByRole("button", { name: /^Delete the room of/ }));
    await waitFor(() => expect(deletes()).toEqual([`/api/admin/rooms/${ROOM}`]));
    expect(confirm.mock.calls[0][0]).toMatch(/cannot be undone/);
    expect(confirm.mock.calls[0][0]).toMatch(/benchmark keeps its own saved copy/);
    expect(onRoomDeleted).toHaveBeenCalledWith(ROOM);
    await waitFor(() => expect(screen.queryByRole("button", { name: /^Delete the room of/ })).toBeNull());
  });

  it("deletes nothing when the answer is no", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(false);
    render(<Admin />);
    await userEvent.click(await screen.findByRole("button", { name: /^Delete the room of/ }));
    await userEvent.click(screen.getByRole("button", { name: "Delete Aqua" }));
    expect(deletes()).toEqual([]);
  });

  it("deletes a product, a saved photo and a line of the history", async () => {
    vi.spyOn(window, "confirm").mockReturnValue(true);
    const onChange = vi.fn();
    render(<Admin onChange={onChange} />);
    await userEvent.click(await screen.findByRole("button", { name: "Delete Aqua" }));
    await waitFor(() => expect(deletes()).toContain("/api/marbles/cccccccccccccccc"));
    expect(onChange).toHaveBeenCalled(); // the customer page's catalogue is read again
    await userEvent.click(await screen.findByRole("button", { name: "Delete the saved photo Slab photo" }));
    await waitFor(() => expect(deletes()).toContain("/api/seller/tiles/dddddddddddddddd"));
    await userEvent.click(await screen.findByRole("button", { name: "Delete the history line: Saved a tile" }));
    await waitFor(() => expect(deletes()).toContain("/api/seller/history/eeeeeeeeeeeeeeee"));
  });

  it("shows each list as it arrives", async () => {
    // the products' photos used to wait for the slowest list
    let release: (v: Response) => void = () => undefined;
    const slow = new Promise<Response>((r) => { release = r; });
    const inner = vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation(async (input, init) =>
      String(input) === "/api/admin/training" ? slow : inner(input, init));
    render(<Admin />);
    expect(await screen.findByRole("img", { name: "Aqua" })).toBeInTheDocument();
    release(reply({ products: 0, photos: 0, edits: 0, sellers: [] }));
  });
});
