/**
 * A tile of its own for each wall: the wall buttons say where the next tile goes, and
 * nothing changes on the photo until one is picked. The requests are the only thing mocked.
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Marble, Room, ScanSurface } from "../api";
import { AuthProvider } from "../auth";
import { defaultLook } from "../lib/surfaceTiles";
import { RoomView } from "../pages/RoomView";

vi.mock("../lib/image", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../lib/image")>()),
  downscaleImage: vi.fn(async (f: Blob) => f), // jsdom has no canvas to shrink a photo with
}));

const ROOM = "aaaaaaaaaaaaaaaa";
const NEXT_ROOM = "bbbbbbbbbbbbbbbb";
const marble = (id: string, name: string) => ({
  id, name, image_url: `/files/marbles/${id}.jpg`, width_mm: 600, height_mm: 600, finish: "polished",
  surfaces: ["floor", "wall", "countertop"], owner_id: "u1", thickness_mm: 20, overhang_mm: 20, edge_profile: "square",
}) as unknown as Marble;
const AQUA = marble("cccccccccccccccc", "Aqua");
const ONYX = marble("eeeeeeeeeeeeeeee", "Onyx");

const surface = (id: string, kind: string, label: string) => ({
  id, kind, label, group: null, quad: [[0, 0], [10, 0], [10, 10], [0, 10]],
  width_mm: 1000, height_mm: 1000, offset_mm: [0, 0], splits: [], parts: {},
}) as unknown as ScanSurface;
const SURFACES = [surface("floor", "floor", "Floor"), surface("wall-1", "wall", "Wall 1"), surface("wall-2", "wall", "Wall 2")];
const roomOf = (id: string) => ({
  id, image_url: `/files/rooms/${id}.jpg`, width: 800, height: 600, scan: { status: "ok", surfaces: SURFACES },
}) as unknown as Room;

interface Layer { marble_id: string; surface_ids: string[]; grout_mm: number; layout: string }
let composes: { room: string; layers: Layer[] }[] = [];

const reply = (data: unknown, status = 200) =>
  ({ ok: status < 400, status, statusText: "OK", json: async () => data }) as unknown as Response;

class LoadingImage {
  onload: (() => void) | null = null;
  set src(_: string) {
    setTimeout(() => this.onload?.(), 0);
  }
}

beforeEach(() => {
  composes = [];
  window.location.hash = "";
  URL.createObjectURL = vi.fn(() => "blob:preview");
  URL.revokeObjectURL = vi.fn();
  vi.stubGlobal("Image", LoadingImage);
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const url = String(input);
    if (url.startsWith("/api/auth/me")) return reply({ detail: "sign in first" }, 401);
    if (url === "/api/rooms" && init?.method === "POST") return reply(roomOf(NEXT_ROOM));
    const c = url.match(/^\/api\/rooms\/([0-9a-f]{16})\/compose$/);
    if (c) {
      composes.push({ room: c[1], layers: (JSON.parse(String(init?.body)) as { layers: Layer[] }).layers });
      return reply({ image_url: "/files/renders/r.jpg" });
    }
    return reply([]);
  }));
});
afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

type Stored = { k: string; p: string; t: string; l?: object };
const ALL_AQUA: Stored = { k: "wall", p: AQUA.id, t: "all" };

/** The room view on the test room; what it returns gives it other props, as the app does. */
function open(layers: Stored[] = [ALL_AQUA]) {
  const products = [AQUA, ONYX];
  const initial = { product: AQUA, kind: "wall" as const };
  const restore = { room: roomOf(ROOM), layers: layers as never };
  const view = (over: Partial<Parameters<typeof RoomView>[0]>) => (
    <AuthProvider>
      <RoomView onBack={() => undefined} onChangeRoom={() => undefined} products={products} initial={initial}
        restore={restore} onFix={() => undefined} {...over} />
    </AuthProvider>
  );
  const { rerender } = render(view({}));
  return (over: Partial<Parameters<typeof RoomView>[0]>) => rerender(view(over));
}

/** The walls' tiles as the last compose asked for them: [tile, walls]. */
const drawn = () => (composes[composes.length - 1]?.layers ?? []).map((l) => [l.marble_id, l.surface_ids]);
const settled = async (n: number) => {
  await waitFor(() => expect(composes.length).toBe(n));
  await waitFor(() => expect(screen.queryByText("Updating…")).toBeNull());
};
/** Long enough for a compose to have been asked, had there been one. */
const quiet = () => new Promise((r) => setTimeout(r, 350));
const press = (name: string) => userEvent.click(screen.getByRole("radio", { name }));
const tray = () => document.querySelector(".room-view .tray") as HTMLElement;
const pick = (name: RegExp) => userEvent.click(within(tray()).getByTitle(name));
const chosen = () => within(tray()).queryAllByRole("button", { pressed: true }).map((b) => b.title.split(" ")[0]);

describe("a tile per wall", () => {
  it("leaves the photo alone when a wall is selected, and lays the next tile on that wall only", async () => {
    open();
    await settled(1);
    expect(drawn()).toEqual([[AQUA.id, ["wall-1", "wall-2"]]]);

    await press("Wall 2");
    await quiet();
    expect(composes.length).toBe(1);
    expect(chosen()).toEqual(["Aqua"]); // what lies there now

    await pick(/Onyx/);
    await settled(2);
    expect(drawn()).toEqual([[AQUA.id, ["wall-1"]], [ONYX.id, ["wall-2"]]]);

    await press("Wall 1");
    expect(chosen()).toEqual(["Aqua"]);
    await press("Wall 2");
    expect(chosen()).toEqual(["Onyx"]);
    await quiet();
    expect(composes.length).toBe(2);
  });

  it("marks no tile for all walls while they differ, and lays one on every wall when it is picked", async () => {
    open([ALL_AQUA, { k: "wall", p: ONYX.id, t: "wall-2" }]);
    await settled(1);
    expect(screen.getByRole("radio", { name: "All walls" })).toBeChecked();
    expect(chosen()).toEqual([]);
    expect(screen.getByText("Differs by wall")).toBeInTheDocument();

    await pick(/Onyx/);
    await settled(2);
    expect(drawn()).toEqual([[ONYX.id, ["wall-1", "wall-2"]]]);
    expect(chosen()).toEqual(["Onyx"]);
  });

  it("changes the joint of every wall without changing their tiles, and of one wall only when it is selected", async () => {
    open([ALL_AQUA, { k: "wall", p: ONYX.id, t: "wall-2" }]);
    await settled(1);
    const gap = async (mm: string) => {
      await userEvent.click(screen.getByRole("button", { name: "Grout" }));
      fireEvent.change(within(screen.getByRole("dialog")).getByRole("slider"), { target: { value: mm } });
      await userEvent.click(screen.getByRole("button", { name: "Close" }));
    };
    await gap("6");
    await settled(2);
    expect(drawn()).toEqual([[AQUA.id, ["wall-1"]], [ONYX.id, ["wall-2"]]]);
    expect(composes[1].layers.map((l) => l.grout_mm)).toEqual([6, 6]);

    await press("Wall 2");
    await gap("9");
    await settled(3);
    expect(composes[2].layers.map((l) => l.grout_mm)).toEqual([6, 9]);
  });

  it("gives every wall the grout picked for all of them, also the one the first wall has already", async () => {
    const white = { ...defaultLook("wall"), grout_color: "#ffffff" };
    open([{ ...ALL_AQUA, l: white }, { k: "wall", p: AQUA.id, t: "wall-2", l: { ...defaultLook("wall"), grout_color: "#c09489", layout: "staggered" } }]);
    await settled(1);
    expect(composes[0].layers.length).toBe(2);
    await userEvent.click(screen.getByRole("button", { name: "Grout" }));
    const colours = within(screen.getByRole("group", { name: "Grout colour" }));
    expect(colours.queryByRole("button", { pressed: true })).toBeNull(); // they differ: none is "the" colour
    await userEvent.click(colours.getByRole("button", { name: /White/ }));
    await userEvent.click(screen.getByRole("button", { name: "Close" }));
    await settled(2);
    await userEvent.click(screen.getByRole("button", { name: "Menu" }));
    expect(screen.getByLabelText("Pattern")).toHaveDisplayValue("Varies");
    await userEvent.selectOptions(screen.getByLabelText("Pattern"), "straight");
    await settled(3);
    expect(drawn()).toEqual([[AQUA.id, ["wall-1", "wall-2"]]]);
  });

  it("lays a tile picked on the products page on the wall that is selected", async () => {
    const again = open();
    await settled(1);
    await press("Wall 2");
    again({ initial: { product: ONYX, kind: "wall" } });
    await settled(2);
    expect(drawn()).toEqual([[AQUA.id, ["wall-1"]], [ONYX.id, ["wall-2"]]]);
    expect(screen.getByRole("radio", { name: "Wall 2" })).toBeChecked();
    again({ initial: { product: ONYX, kind: "floor" } });
    await settled(3);
    expect(drawn()).toEqual([[ONYX.id, ["floor"]], [AQUA.id, ["wall-1"]], [ONYX.id, ["wall-2"]]]);
  });

  it("keeps a wall's own tile, and its button, when it is fixed as a box", async () => {
    const again = open([ALL_AQUA, { k: "wall", p: ONYX.id, t: "wall-2" }]);
    await settled(1);
    await press("Wall 2");
    const face = (id: string, label: string) => ({ ...surface(id, "wall", label), group: "box-1" }) as ScanSurface;
    const scan = { status: "ok", surfaces: [SURFACES[0], SURFACES[1], face("wall-3", "Box 1 front"), face("wall-4", "Box 1 side")] };
    again({ scanPatch: { roomId: ROOM, scan: scan as never, kind: "wall", n: 1, replaced: "wall-2" } });
    await settled(2);
    expect(drawn()).toEqual([[AQUA.id, ["wall-1"]], [ONYX.id, ["wall-3", "wall-4"]]]);
    expect(screen.getByRole("radio", { name: "Box 1" })).toBeChecked();
  });

  it("stops splitting when a wall without a tile is selected", async () => {
    const nothing = new Proxy({}, { get: (_, k) => (k === "getImageData" ? () => ({ data: new Uint8ClampedArray(800 * 600 * 4) }) : () => undefined) });
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(nothing as never); // jsdom draws nothing
    vi.stubGlobal("ImageData", class { data: Uint8ClampedArray; constructor(w: number, h: number) { this.data = new Uint8ClampedArray(w * h * 4); } });
    open([{ k: "wall", p: AQUA.id, t: "wall-1" }]);
    await settled(1);
    await userEvent.click(screen.getByRole("button", { name: "Split" }));
    expect(screen.getByRole("button", { name: "Done" })).toBeInTheDocument();
    await press("Wall 2");
    expect(screen.queryByRole("button", { name: "Done" })).toBeNull();
  });

  it("takes the tile off the selected wall and leaves the other one's", async () => {
    open();
    await settled(1);
    await press("Wall 2");
    await userEvent.click(screen.getByRole("button", { name: "Menu" }));
    await userEvent.click(screen.getByRole("button", { name: "Remove the tile on Wall 2" }));
    await settled(2);
    expect(drawn()).toEqual([[AQUA.id, ["wall-1"]]]);
    expect(screen.getByText("No tile picked yet")).toBeInTheDocument(); // on Wall 2
  });

  it("shows the wall buttons while no tile is laid", async () => {
    open([{ k: "floor", p: AQUA.id, t: "all" }]);
    await settled(1);
    expect(screen.getAllByRole("radio").map((r) => r.textContent)).toEqual(["All walls", "Wall 1", "Wall 2"]);
    await press("Wall 1");
    await pick(/Onyx/);
    await settled(2);
    expect(drawn()).toEqual([[AQUA.id, ["floor"]], [ONYX.id, ["wall-1"]]]);
  });

  it("opens a link that named one wall with that wall selected", async () => {
    open([{ k: "wall", p: ONYX.id, t: "wall-2" }]);
    await settled(1);
    expect(drawn()).toEqual([[ONYX.id, ["wall-2"]]]);
    expect(screen.getByRole("radio", { name: "Wall 2" })).toBeChecked();
  });

  it("opens a link that names a wall the room no longer has", async () => {
    open([ALL_AQUA, { k: "wall", p: ONYX.id, t: "wall-7" }]);
    await settled(1);
    expect(drawn()).toEqual([[AQUA.id, ["wall-1", "wall-2"]]]);
    expect(chosen()).toEqual(["Aqua"]);
    await waitFor(() => expect(decodeURIComponent(window.location.hash)).not.toContain("wall-7"));
  });

  it("starts the next photo with one tile: the old room's Wall 2 is not the new one's", async () => {
    open([ALL_AQUA, { k: "wall", p: ONYX.id, t: "wall-2" }]);
    await settled(1);
    await press("Wall 2");
    const input = screen.getByText("New photo").closest("label")!.querySelector<HTMLInputElement>("input[type=file]")!;
    await userEvent.upload(input, new File(["x"], "room.jpg", { type: "image/jpeg" }));
    await waitFor(() => expect(composes[composes.length - 1].room).toBe(NEXT_ROOM));
    expect(drawn()).toEqual([[AQUA.id, ["wall-1", "wall-2"]]]);
    expect(screen.getByRole("radio", { name: "All walls" })).toBeChecked();
  });
});
