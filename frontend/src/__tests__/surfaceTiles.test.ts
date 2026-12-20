/**
 * Which tile is on which surface: every wall may have its own, "All walls" lays one on
 * all of them, and what the server is asked to draw follows from it.
 */
import { describe, expect, it } from "vitest";

import type { Look, Marble, ScanSurface } from "../api";
import {
  carryTile, changeTile, composeLayersOf, differing, forNewRoom, forScan, freshProducts, layTile, overview, takeOff, tileOn, type KindTiles, type Laid,
} from "../lib/surfaceTiles";

const look: Look = { layout: "straight", grout_mm: 2, grout_color: "#d8d4cc", rotation_deg: 0 };
const marble = (id: string) => ({ id, name: id, surfaces: ["floor", "wall", "countertop"] }) as unknown as Marble;
const laid = (id: string, over: Partial<Laid> = {}): Laid => ({ product: marble(id), look, ...over });
const surface = (id: string, kind: ScanSurface["kind"], group: string | null = null): ScanSurface => ({
  id, kind, label: id, group, quad: [[0, 0], [1, 0], [1, 1], [0, 1]], width_mm: 1000, height_mm: 1000,
  offset_mm: [0, 0], splits: [], parts: {},
});

const WALLS = ["wall-1", "wall-2", "wall-3"];
const everywhere = (id: string): KindTiles => ({ all: laid(id), own: {} });
const on = (t: KindTiles | undefined) => WALLS.map((w) => tileOn(t, w)?.product.id ?? null);

describe("a tile per surface", () => {
  it("lays a tile on one wall and leaves the others theirs", () => {
    expect(on(layTile(everywhere("a"), "wall-2", laid("b")))).toEqual(["a", "b", "a"]);
  });

  it("lays the first tile on one wall only", () => {
    expect(on(layTile(undefined, "wall-2", laid("b")))).toEqual([null, "b", null]);
  });

  it("lays one tile on every wall, replacing the separate ones", () => {
    const mixed = layTile(everywhere("a"), "wall-2", laid("b"));
    expect(on(layTile(mixed, "all", laid("c")))).toEqual(["c", "c", "c"]);
  });

  it("changes the grout of one wall only", () => {
    const t = changeTile(everywhere("a"), "wall-2", { look: { grout_mm: 8 } });
    expect(WALLS.map((w) => tileOn(t, w)?.look.grout_mm)).toEqual([2, 8, 2]);
    expect(on(t)).toEqual(["a", "a", "a"]);
  });

  it("changes the grout of every wall, each keeping its tile, and a bare wall stays bare", () => {
    const mixed = takeOff(layTile(everywhere("a"), "wall-2", laid("b")), "wall-3", WALLS);
    const t = changeTile(mixed, "all", { look: { grout_mm: 8 } });
    expect(WALLS.map((w) => tileOn(t, w)?.look.grout_mm)).toEqual([8, 8, undefined]);
    expect(on(t)).toEqual(["a", "b", null]);
  });

  it("changes only what was changed: each wall keeps its own pattern", () => {
    const t = layTile(everywhere("a"), "wall-2", laid("b", { look: { ...look, layout: "staggered" } }));
    expect(WALLS.map((w) => tileOn(changeTile(t, "all", { look: { grout_mm: 8 } }), w)?.look.layout)).toEqual(["straight", "staggered", "straight"]);
  });

  it("says which settings the walls do not share", () => {
    const t = layTile(everywhere("a"), "wall-2", laid("b", { look: { ...look, layout: "staggered", grout_mm: 5 } }));
    expect(differing(t, WALLS)).toEqual(["layout", "grout_mm"]);
    expect(differing(t, ["wall-1", "wall-3"])).toEqual([]);
    expect(differing(takeOff(everywhere("a"), "wall-2", WALLS), WALLS)).toEqual([]); // a bare wall has no joints
    expect(differing(undefined, WALLS)).toEqual([]);
  });

  it("goes with a wall that is saved again as a box, and back", () => {
    const flat = [surface("wall-1", "wall"), surface("wall-2", "wall")];
    const boxed = [surface("wall-1", "wall"), surface("wall-3", "wall", "box-1"), surface("wall-4", "wall", "box-1")];
    const t = { wall: layTile(everywhere("a"), "wall-2", laid("b")) };
    const { tiles: there, to } = carryTile(t, flat, boxed, "wall-2");
    expect(to).toEqual({ from: "wall-2", to: "group:box-1" });
    expect(tileOn(there.wall, "group:box-1")?.product.id).toBe("b");
    const back = carryTile(there, boxed, flat, "wall-4");
    expect(tileOn(back.tiles.wall, "wall-2")?.product.id).toBe("b");
    // saved as itself, or a wall added: nothing moves
    expect(carryTile(t, flat, flat, "wall-2")).toEqual({ tiles: t, to: null });
    expect(carryTile(t, flat, [...flat, surface("wall-3", "wall")], undefined)).toEqual({ tiles: t, to: null });
  });

  it("changes a slab's edge, starting from the product's own when none was set", () => {
    const slab = { ...marble("c"), thickness_mm: 20, overhang_mm: 10, edge_profile: "eased" } as Marble;
    const t = changeTile({ all: { product: slab, look }, own: {} }, "all", { edge: { thickness_mm: 40 } });
    expect(t?.all?.edge).toEqual({ thickness_mm: 40, overhang_mm: 10, edge_profile: "eased" });
  });

  it("changes nothing on a wall that has no tile", () => {
    const t = layTile(undefined, "wall-1", laid("a"));
    expect(changeTile(t, "wall-2", { look: { grout_mm: 8 } })).toEqual(t);
    expect(changeTile(undefined, "all", { look: { grout_mm: 8 } })).toBeUndefined();
  });

  it("takes the tile off one wall", () => {
    expect(on(takeOff(everywhere("a"), "wall-2", WALLS))).toEqual(["a", null, "a"]);
  });

  it("is empty once the last wall was cleared, one by one or all at once", () => {
    let t: KindTiles | undefined = everywhere("a");
    for (const w of WALLS) t = takeOff(t, w, WALLS);
    expect(t).toBeUndefined();
    expect(takeOff(layTile(everywhere("a"), "wall-2", laid("b")), "all", WALLS)).toBeUndefined();
  });

  it("forgets the tile of a wall that is gone, and only that", () => {
    const two = [surface("wall-1", "wall"), surface("wall-3", "wall")];
    const tiles = { wall: layTile(everywhere("a"), "wall-2", laid("b")), floor: everywhere("f") };
    expect(forScan(tiles, two)).toEqual({ wall: everywhere("a"), floor: everywhere("f") });
    expect(forScan({ wall: layTile(undefined, "wall-2", laid("b")) }, two)).toEqual({});
    expect(forScan({ wall: everywhere("a") }, [])).toEqual({ wall: everywhere("a") }); // no wall found: the pick stays
  });

  it("is the same object when the scan changes nothing (no new compose for it)", () => {
    const tiles = { wall: layTile(everywhere("a"), "wall-2", laid("b")) };
    expect(forScan(tiles, [surface("wall-1", "wall"), surface("wall-2", "wall")])).toBe(tiles);
  });

  it("takes an edited product into every surface it lies on", () => {
    const tiles = { wall: takeOff(layTile(everywhere("a"), "wall-2", laid("b")), "wall-3", WALLS)! };
    const edited = { ...marble("b"), name: "renamed" };
    const out = freshProducts(tiles, [tiles.wall.all!.product, edited]);
    expect(tileOn(out.wall, "wall-2")?.product).toBe(edited);
    expect(on(out.wall)).toEqual(["a", "b", null]);
    expect(freshProducts(out, [tiles.wall.all!.product, edited])).toBe(out);
  });
});

describe("what 'All walls' shows", () => {
  it("is the tile, while every wall has the same one", () => {
    expect(overview(everywhere("a"), WALLS)).toEqual({ laid: laid("a"), mixed: false });
    expect(overview(undefined, WALLS)).toEqual({ laid: null, mixed: false });
  });

  it("says the walls differ: another tile, or a bare one", () => {
    const two = overview(layTile(everywhere("a"), "wall-1", laid("b")), WALLS);
    expect(two.mixed).toBe(true);
    expect(two.laid?.product.id).toBe("b"); // the first wall's: where the grout and the pattern start from
    expect(overview(takeOff(everywhere("a"), "wall-1", WALLS), WALLS)).toEqual({ laid: laid("a"), mixed: true });
  });

  it("is the picked tile while the room has no such surface yet", () => {
    expect(overview(everywhere("a"), [])).toEqual({ laid: laid("a"), mixed: false });
  });
});

describe("a new room", () => {
  const two = [surface("wall-1", "wall"), surface("wall-2", "wall")];

  it("takes the tile that was seen first, for all its walls, and no separate ones", () => {
    expect(forNewRoom({ wall: layTile(everywhere("a"), "wall-2", laid("b")) }, two)).toEqual({ wall: everywhere("a") });
    expect(forNewRoom({ wall: layTile(everywhere("a"), "wall-1", laid("b")) }, two)).toEqual({ wall: everywhere("b") });
  });

  it("takes the one tile there was when it was on a single wall", () => {
    expect(forNewRoom({ wall: layTile(undefined, "wall-2", laid("b")) }, two)).toEqual({ wall: everywhere("b") });
    expect(forNewRoom({ wall: everywhere("a") }, [])).toEqual({ wall: everywhere("a") });
    expect(forNewRoom({}, two)).toEqual({});
  });
});

describe("what the server is asked to draw", () => {
  const surfaces = [
    surface("wall-1", "wall"), surface("floor", "floor"), surface("wall-2", "wall"), surface("counter-1", "countertop"),
    surface("counter-1-edge", "counter_edge"), surface("wall-3", "wall", "box-1"), surface("wall-4", "wall", "box-1"),
  ];

  it("is one layer for the walls that share a tile and its look, in the scan's order", () => {
    const layers = composeLayersOf(surfaces, { wall: everywhere("a"), floor: everywhere("f") });
    expect(layers).toEqual([
      { surface_ids: ["floor"], marble_id: "f", ...look },
      { surface_ids: ["wall-1", "wall-2", "wall-3", "wall-4"], marble_id: "a", ...look },
    ]);
  });

  it("is a layer more for a wall with another tile, or the same tile with another joint", () => {
    const other = composeLayersOf(surfaces, { wall: layTile(everywhere("a"), "wall-2", laid("b")) });
    expect(other.map((l) => [l.marble_id, l.surface_ids])).toEqual([["a", ["wall-1", "wall-3", "wall-4"]], ["b", ["wall-2"]]]);
    const joint = composeLayersOf(surfaces, { wall: changeTile(everywhere("a"), "wall-2", { look: { grout_mm: 8 } }) });
    expect(joint.map((l) => [l.grout_mm, l.surface_ids])).toEqual([[2, ["wall-1", "wall-3", "wall-4"]], [8, ["wall-2"]]]);
  });

  it("tiles every side of a box with the box's tile", () => {
    const layers = composeLayersOf(surfaces, { wall: layTile(undefined, "group:box-1", laid("b")) });
    expect(layers.map((l) => l.surface_ids)).toEqual([["wall-3", "wall-4"]]);
  });

  it("leaves a bare wall and a wall that is not there out", () => {
    const bare = takeOff(layTile(everywhere("a"), "wall-9", laid("b")), "wall-1", ["wall-1", "wall-2", "group:box-1"]);
    expect(composeLayersOf(surfaces, { wall: bare }).map((l) => l.surface_ids)).toEqual([["wall-2", "wall-3", "wall-4"]]);
    expect(composeLayersOf(surfaces, { wall: layTile(undefined, "wall-9", laid("b")) })).toEqual([]);
  });

  it("sends a slab's edge for a countertop, and never for a wall", () => {
    const edge = { thickness_mm: 40, overhang_mm: 20, edge_profile: "square" as const };
    const layers = composeLayersOf(surfaces, {
      countertop: { all: laid("c", { edge }), own: {} }, wall: { all: laid("a", { edge }), own: {} },
    });
    expect(layers[0]).not.toHaveProperty("thickness_mm");
    expect(layers[1]).toEqual({ surface_ids: ["counter-1"], marble_id: "c", ...look, ...edge });
  });
});
