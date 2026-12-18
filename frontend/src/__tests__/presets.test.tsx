/**
 * Preset rooms: a room kept to start from again. Where the room's photo is chosen there
 * is a list of them (the seller's own, and the ones the admin shares); picking one opens
 * a copy, exactly as a fresh upload would. The open room is saved as a preset under a
 * name, and taken off the list again.
 *
 * The requests are the only thing mocked.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Marble, Room } from "../api";
import { AuthProvider } from "../auth";
import { RoomView } from "../pages/RoomView";

const tile = {
  id: "cccccccccccccccc", name: "Aqua", image_url: "/files/marbles/c.jpg", width_mm: 600, height_mm: 600,
  finish: "polished", surfaces: ["floor"], owner_id: "u1", thickness_mm: 20, overhang_mm: 20,
  edge_profile: "square",
} as unknown as Marble;

const own = { id: "p1p1p1p1p1p1p1p1", name: "Kitchen with an island", shared: false, image_url: "/files/rooms/p1.jpg", width: 800, height: 600 };
const shared = { id: "p2p2p2p2p2p2p2p2", name: "Showroom bathroom", shared: true, image_url: "/files/rooms/p2.jpg", width: 800, height: 600 };
const aRoom = (id: string, preset: Room["preset"] = null) =>
  ({ id, image_url: `/files/rooms/${id}.jpg`, width: 800, height: 600, preset, scan: { status: "ok", surfaces: [] } }) as unknown as Room;

interface Call { url: string; method: string; body?: unknown }
let calls: Call[] = [];
let presets: unknown[] = [];

const reply = (data: unknown, status = 200) =>
  ({ ok: status < 400, status, statusText: "OK", json: async () => data }) as unknown as Response;

beforeEach(() => {
  calls = [];
  presets = [own, shared];
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    calls.push({ url, method, body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined });
    if (url.startsWith("/api/auth/me")) return reply({ detail: "Not signed in" }, 401);
    if (url === "/api/presets") return reply(presets);
    if (url.endsWith("/open")) return reply(aRoom("copycopycopycopy"));
    if (url.endsWith("/preset") && method === "POST") {
      const name = (JSON.parse(String(init?.body)) as { name: string }).name;
      presets = [{ ...own, id: "aaaaaaaaaaaaaaaa", name }];
      return reply({ ...own, id: "aaaaaaaaaaaaaaaa", name });
    }
    if (url.endsWith("/preset") && method === "DELETE") {
      presets = [];
      return reply({ ok: true });
    }
    return reply([]);
  }));
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  window.location.hash = "";
});

const made = (method: string) => calls.filter((c) => c.method === method).map((c) => c.url);

function show(room?: Room) {
  render(
    <AuthProvider>
      <RoomView onBack={() => undefined} onChangeRoom={() => undefined} products={[tile]} initial={{ product: tile, kind: "floor" }} onFix={() => {}}
        restore={room ? { room, layers: [] } : null} />
    </AuthProvider>,
  );
}

/** The saved-room buttons are in the open room's Menu. */
async function openMenu() {
  await userEvent.click(await screen.findByRole("button", { name: "Menu" }));
}

describe("starting from a preset", () => {
  it("lists the seller's own and the admin's shared ones where the photo is chosen", async () => {
    show();
    expect(await screen.findByText("Or start from a saved room")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Kitchen with an island.*Your preset/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Showroom bathroom.*Shared by the admin/ })).toBeInTheDocument();
  });

  it("opens the one picked as a fresh upload would, without uploading anything", async () => {
    show();
    await userEvent.click(await screen.findByRole("button", { name: /Showroom bathroom/ }));

    await waitFor(() => expect(screen.getByAltText("Your room")).toHaveAttribute("src", "/files/rooms/copycopycopycopy.jpg"));
    expect(made("POST")).toEqual([`/api/presets/${shared.id}/open`]);
    expect(screen.getByRole("button", { name: "Edit" })).toBeEnabled(); // the room is open
  });

  it("shows no list when there is no preset", async () => {
    presets = [];
    show();
    await waitFor(() => expect(calls.some((c) => c.url === "/api/presets")).toBe(true));
    expect(screen.queryByText("Or start from a saved room")).toBeNull();
  });

  it("says what went wrong when a preset cannot be opened", async () => {
    vi.mocked(fetch).mockImplementationOnce(vi.mocked(fetch).getMockImplementation()!); // /api/auth/me
    show();
    const button = await screen.findByRole("button", { name: /Kitchen with an island/ });
    const inner = vi.mocked(fetch).getMockImplementation()!;
    vi.mocked(fetch).mockImplementation(async (input, init) =>
      String(input).endsWith("/open") ? reply({ detail: "no such preset" }, 404) : inner(input, init));
    await userEvent.click(button);
    expect(await screen.findByText("no such preset")).toBeInTheDocument();
    expect(screen.getByText("Now show us your room")).toBeInTheDocument(); // still where it was
  });

  it("offers the saved rooms from an open room too, behind a button", async () => {
    show(aRoom("aaaaaaaaaaaaaaaa"));
    await openMenu(); // the room's tools are in its Menu
    const toggle = await screen.findByRole("button", { name: "Start from a saved room" });
    expect(screen.queryByRole("button", { name: /Showroom bathroom/ })).toBeNull();
    await userEvent.click(toggle);
    await userEvent.click(screen.getByRole("button", { name: /Showroom bathroom/ }));
    await waitFor(() => expect(screen.getByAltText("Your room")).toHaveAttribute("src", "/files/rooms/copycopycopycopy.jpg"));
  });
});

describe("saving the open room as a preset", () => {
  it("asks for a name, saves it, and then offers to take it off again", async () => {
    presets = [];
    vi.spyOn(window, "prompt").mockReturnValue("  Kitchen  ");
    show(aRoom("aaaaaaaaaaaaaaaa"));
    await openMenu(); // the room's tools are in its Menu

    await userEvent.click(await screen.findByRole("button", { name: "Save as preset" }));
    expect(await screen.findByText(/Saved as a preset/)).toHaveTextContent("Saved as a preset: Kitchen");
    expect(calls.find((c) => c.method === "POST")).toEqual(
      { url: "/api/rooms/aaaaaaaaaaaaaaaa/preset", method: "POST", body: { name: "Kitchen" } });
    // it is in the list of saved rooms now
    expect(await screen.findByRole("button", { name: "Start from a saved room" })).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "Remove from presets" }));
    expect(await screen.findByRole("button", { name: "Save as preset" })).toBeInTheDocument();
    expect(made("DELETE")).toEqual(["/api/rooms/aaaaaaaaaaaaaaaa/preset"]);
  });

  it("saves nothing without a name", async () => {
    const prompt = vi.spyOn(window, "prompt").mockReturnValue(null);
    show(aRoom("aaaaaaaaaaaaaaaa"));
    await openMenu(); // the room's tools are in its Menu
    await userEvent.click(await screen.findByRole("button", { name: "Save as preset" }));
    prompt.mockReturnValue("   ");
    await userEvent.click(screen.getByRole("button", { name: "Save as preset" }));
    expect(made("POST")).toEqual([]);
  });

  it("is not offered on a room that is somebody else's (the admin has every room open)", async () => {
    show({ ...aRoom("aaaaaaaaaaaaaaaa"), mine: false } as Room);
    await openMenu(); // the room's tools are in its Menu
    // the room is there (the saved rooms are offered), but it is not the admin's to keep
    expect(await screen.findByRole("button", { name: "Start from a saved room" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Save as preset" })).not.toBeInTheDocument();
  });

  it("names a room that is a preset already, and says when every seller has it", async () => {
    show(aRoom("aaaaaaaaaaaaaaaa", { name: "Showroom bathroom", shared: true }));
    await openMenu(); // the room's tools are in its Menu
    expect(await screen.findByText(/Saved as a preset/)).toHaveTextContent(
      "Saved as a preset: Showroom bathroom (shared with every seller)");
    expect(screen.getByRole("button", { name: "Remove from presets" })).toBeInTheDocument();
  });
});
