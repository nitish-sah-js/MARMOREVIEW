import { describe, expect, it } from "vitest";

import type { Marble } from "../api";
import { GROUT_COLORS, sameColor } from "../lib/grout";
import { searchTiles, sortTiles } from "../lib/tileList";

const tile = (id: string, name: string, w = 600, h = 600, finish = "polished") =>
  ({ id, name, width_mm: w, height_mm: h, finish }) as Marble;
// the server's order: newest first
const tiles = [tile("1", "Zebra Onyx"), tile("2", "alpine White", 300, 600, "matte"), tile("3", "Aqua Mist 10"), tile("4", "Aqua Mist 2")];

describe("searching the tiles", () => {
  it("returns everything for nothing typed", () => {
    expect(searchTiles(tiles, "")).toBe(tiles);
    expect(searchTiles(tiles, "   ")).toBe(tiles);
  });

  it("finds by name in any case, by finish, and by size", () => {
    expect(searchTiles(tiles, "ALPINE").map((t) => t.id)).toEqual(["2"]);
    expect(searchTiles(tiles, "matte").map((t) => t.id)).toEqual(["2"]);
    expect(searchTiles(tiles, "300x600").map((t) => t.id)).toEqual(["2"]);
    expect(searchTiles(tiles, "300×600").map((t) => t.id)).toEqual(["2"]);
  });

  it("wants every word", () => {
    expect(searchTiles(tiles, "aqua mist").map((t) => t.id)).toEqual(["3", "4"]);
    expect(searchTiles(tiles, "aqua onyx")).toEqual([]);
  });
});

describe("sorting the tiles", () => {
  const ids = (list: Marble[]) => list.map((t) => t.id);

  it("keeps the server's order for new first, and turns it round for old first", () => {
    expect(ids(sortTiles(tiles, "new"))).toEqual(["1", "2", "3", "4"]);
    expect(ids(sortTiles(tiles, "old"))).toEqual(["4", "3", "2", "1"]);
  });

  it("sorts by name both ways, numbers as numbers and case ignored", () => {
    expect(ids(sortTiles(tiles, "az"))).toEqual(["2", "4", "3", "1"]);
    expect(ids(sortTiles(tiles, "za"))).toEqual(["1", "3", "4", "2"]);
  });

  it("leaves the list it was given alone", () => {
    const before = ids(tiles);
    sortTiles(tiles, "old");
    sortTiles(tiles, "az");
    expect(ids(tiles)).toEqual(before);
  });
});

describe("the grout colours", () => {
  it("are 25 distinct colours in the form the server takes, five to a row", () => {
    expect(GROUT_COLORS).toHaveLength(25);
    expect(new Set(GROUT_COLORS.map((c) => c.hex)).size).toBe(25);
    for (const c of GROUT_COLORS) expect(c.hex).toMatch(/^#[0-9a-f]{6}$/);
  });

  it("compares colours without minding case", () => {
    expect(sameColor("#D8D4CC", "#d8d4cc")).toBe(true);
    expect(sameColor("#ffffff", "#fffffe")).toBe(false);
  });
});
