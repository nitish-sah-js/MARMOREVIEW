import { describe, expect, it } from "vitest";

import type { Marble } from "../api";
import { collectionsOf, coloursOf, filterProducts, isFiltered, NO_FILTER, sizeKey, sizesOf } from "../lib/shopFilter";

const tile = (id: string, name: string, w: number, h: number, finish: string, surfaces: string[], colour = "", collection = "") =>
  ({ id, name, width_mm: w, height_mm: h, finish, surfaces, colour, collection }) as Marble;
const all = [
  tile("1", "Nero", 600, 600, "polished", ["floor", "wall"], "black", "Stone"),
  tile("2", "Calacatta", 1200, 600, "honed", ["countertop"], "white", "Marble Collection"),
  tile("3", "Sand", 600, 600, "matte", ["floor"], "beige", "stone"),
  tile("4", "Mini", 300, 300, "matte", ["wall"]),
];

describe("the shop's filters", () => {
  it("name a size as width × height, and list each once, the smallest first", () => {
    expect(sizeKey(all[0])).toBe("600×600");
    expect(sizesOf(all)).toEqual(["300×300", "600×600", "1200×600"]);
  });

  it("pass everything when nothing narrows", () => {
    expect(filterProducts(all, NO_FILTER)).toHaveLength(4);
    expect(isFiltered(NO_FILTER)).toBe(false);
  });

  it("narrow by section, finish and size, all together", () => {
    const ids = (f: Partial<typeof NO_FILTER>) => filterProducts(all, { ...NO_FILTER, ...f }).map((m) => m.id);
    expect(ids({ section: "floor" })).toEqual(["1", "3"]);
    expect(ids({ finish: "matte" })).toEqual(["3", "4"]);
    expect(ids({ size: "600×600" })).toEqual(["1", "3"]);
    expect(ids({ section: "floor", finish: "matte", size: "600×600" })).toEqual(["3"]);
    expect(ids({ section: "countertop", finish: "matte" })).toEqual([]);
  });

  it("narrow by typed words, and know they are a filter", () => {
    expect(filterProducts(all, { ...NO_FILTER, query: "cala" }).map((m) => m.id)).toEqual(["2"]);
    expect(isFiltered({ ...NO_FILTER, query: " x " })).toBe(true);
    expect(isFiltered({ ...NO_FILTER, query: "   " })).toBe(false);
    expect(isFiltered({ ...NO_FILTER, size: "300×300" })).toBe(true);
  });

  it("offer the colours the catalogue has in the list's order, and its collections A to Z", () => {
    expect(coloursOf(all)).toEqual(["white", "black", "beige"]);
    expect(collectionsOf(all)).toEqual(["Marble Collection", "Stone", "stone"]);
    expect(coloursOf([])).toEqual([]);
  });

  it("narrow by colour and collection, and the typed words reach them too", () => {
    const ids = (f: Partial<typeof NO_FILTER>) => filterProducts(all, { ...NO_FILTER, ...f }).map((m) => m.id);
    expect(ids({ colour: "black" })).toEqual(["1"]);
    expect(ids({ collection: "Marble Collection" })).toEqual(["2"]);
    expect(ids({ colour: "beige", collection: "Stone" })).toEqual([]);
    expect(ids({ query: "beige" })).toEqual(["3"]);
    expect(ids({ query: "marble collection" })).toEqual(["2"]);
    expect(isFiltered({ ...NO_FILTER, colour: "red" })).toBe(true);
    expect(isFiltered({ ...NO_FILTER, collection: "x" })).toBe(true);
  });
});
