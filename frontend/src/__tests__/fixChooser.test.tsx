/**
 * "Fix a surface" on walls and countertops always asks what to do, also when the scan
 * found only one: fix it, add a missing one, or remove it. With one wall the button
 * went straight to replacing it, so a second wall could never be added; and a wall the
 * scan got wrong (two walls found as one) could not be taken out at all.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Marble, Room, ScanSurface } from "../api";
import { AuthProvider } from "../auth";
import { RoomView } from "../pages/RoomView";

const ROOM = "aaaaaaaaaaaaaaaa";

const tile = {
  id: "cccccccccccccccc", name: "Aqua", image_url: "/files/marbles/c.jpg", width_mm: 600, height_mm: 600,
  finish: "polished", surfaces: ["floor", "wall"], owner_id: "u1", thickness_mm: 20, overhang_mm: 20,
  edge_profile: "square",
} as unknown as Marble;

const OTHER = { ...tile, id: "eeeeeeeeeeeeeeee", name: "Onyx" } as Marble;

const surface = (id: string, kind: string, label: string) => ({
  id, kind, label, group: null, quad: [[0, 0], [10, 0], [10, 10], [0, 10]],
  width_mm: 1000, height_mm: 1000, offset_mm: [0, 0], splits: [], parts: {},
}) as unknown as ScanSurface;

const FLOOR = surface("floor", "floor", "Floor");
const WALL_1 = surface("wall-1", "wall", "Wall 1");
const WALL_2 = surface("wall-2", "wall", "Wall 2");

const roomWith = (...surfaces: ScanSurface[]) => ({
  id: ROOM, image_url: `/files/rooms/${ROOM}.jpg`, width: 800, height: 600, scan: { status: "ok", surfaces },
}) as unknown as Room;

interface Call { url: string; method: string; body?: unknown }
let calls: Call[] = [];
let surfaces: ScanSurface[] = [];
let confirmAnswer = true;

const reply = (data: unknown, status = 200) =>
  ({ ok: status < 400, status, statusText: "OK", json: async () => data }) as unknown as Response;

beforeEach(() => {
  calls = [];
  confirmAnswer = true;
  window.location.hash = "";
  vi.stubGlobal("confirm", vi.fn(() => confirmAnswer));
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    calls.push({ url, method, body: typeof init?.body === "string" ? JSON.parse(init.body) : undefined });
    if (url.startsWith("/api/auth/me")) return reply({ detail: "sign in first" }, 401);
    const m = url.match(/^\/api\/rooms\/[0-9a-f]{16}\/scan\/surfaces\/([^/]+)$/);
    if (m && method === "DELETE") {
      surfaces = surfaces.filter((s) => s.id !== decodeURIComponent(m[1]));
      return reply({ status: "ok", surfaces });
    }
    if (url.endsWith("/compose")) return reply({ image_url: "/files/renders/r.jpg" });
    return reply([]);
  }));
});

afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

function open(kind: "floor" | "wall", layers: { k: string; p: string; t: string }[] = [], ...found: ScanSurface[]) {
  surfaces = found;
  const onFix = vi.fn();
  const room = roomWith(...found);
  render(
    <AuthProvider>
      <RoomView onBack={() => undefined} onChangeRoom={() => undefined} products={[tile, OTHER]} initial={{ product: tile, kind }} restore={{ room, layers: layers as never }} onFix={onFix} />
    </AuthProvider>,
  );
  return { onFix, room };
}

const removals = () => calls.filter((c) => c.method === "DELETE");
const chooser = () => screen.findByRole("group", { name: "Which wall is wrong?" });

describe("Fix a surface: fix, add or remove", () => {
  it("offers a missing wall when the scan found only one", async () => {
    const { onFix, room } = open("wall", [], FLOOR, WALL_1);
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    expect(onFix).not.toHaveBeenCalled(); // not straight into replacing the only wall
    await userEvent.click(within(await chooser()).getByRole("button", { name: "Add a missing wall" }));
    expect(onFix).toHaveBeenCalledWith(room, undefined, "wall");
  });

  it("still fixes the only wall", async () => {
    const { onFix, room } = open("wall", [], FLOOR, WALL_1);
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    await userEvent.click(within(await chooser()).getByRole("button", { name: "Wall 1" }));
    expect(onFix).toHaveBeenCalledWith(room, WALL_1, "wall");
  });

  it("removes a wall after asking, and the room then has none", async () => {
    const { onFix } = open("wall", [], FLOOR, WALL_1);
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    await userEvent.click(within(await chooser()).getByRole("button", { name: "Remove Wall 1" }));
    expect(window.confirm).toHaveBeenCalledTimes(1);
    await waitFor(() => expect(removals().map((c) => c.url)).toEqual([`/api/rooms/${ROOM}/scan/surfaces/wall-1`]));
    expect(await screen.findByText("We couldn't find a wall in this photo.")).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: "Which wall is wrong?" })).toBeNull();
    expect(onFix).not.toHaveBeenCalled();
  });

  it("removes nothing when the customer says no", async () => {
    open("wall", [], FLOOR, WALL_1);
    confirmAnswer = false;
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    await userEvent.click(within(await chooser()).getByRole("button", { name: "Remove Wall 1" }));
    expect(window.confirm).toHaveBeenCalledTimes(1);
    expect(removals()).toEqual([]);
    expect(within(await chooser()).getByRole("button", { name: "Wall 1" })).toBeInTheDocument();
  });

  it("takes a removed wall's own tile with it, and leaves the others theirs", async () => {
    open("wall", [{ k: "wall", p: tile.id, t: "all" }, { k: "wall", p: OTHER.id, t: "wall-2" }], FLOOR, WALL_1, WALL_2);
    const composed = () => calls.filter((c) => c.url.endsWith("/compose"));
    const drawn = (c: Call) =>
      (c.body as { layers: { marble_id: string; surface_ids: string[] }[] }).layers.map((l) => [l.marble_id, l.surface_ids]);
    await waitFor(() => expect(composed().length).toBe(1));
    expect(drawn(composed()[0])).toEqual([[tile.id, ["wall-1"]], [OTHER.id, ["wall-2"]]]);

    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    await userEvent.click(within(await chooser()).getByRole("button", { name: "Remove Wall 2" }));
    await waitFor(() => expect(composed().length).toBe(2));
    expect(drawn(composed()[1])).toEqual([[tile.id, ["wall-1"]]]);
    expect(window.location.hash).not.toContain("wall-2");
  });

  it("goes straight to the floor: there is only ever one", async () => {
    const { onFix, room } = open("floor", [], FLOOR, WALL_1);
    await userEvent.click(screen.getByRole("button", { name: "Edit" }));
    expect(onFix).toHaveBeenCalledWith(room, FLOOR, "floor");
  });
});
