import type { Finish, Kind, Marble } from "../api";
import { TILE_COLOURS } from "./colours";
import { searchTiles } from "./tileList";

/** What the seller's product list is narrowed by: a section, a finish, a size, and typed words. */
export interface ShopFilter {
  section: Kind | "all";
  finish: Finish | "all";
  /** a `sizeKey`, or "all" */
  size: string;
  /** a colour of `lib/colours.ts`, or "all" */
  colour: string;
  /** a collection's name, or "all" */
  collection: string;
  query: string;
}

export const NO_FILTER: ShopFilter = { section: "all", finish: "all", size: "all", colour: "all", collection: "all", query: "" };

/** A product's size as a filter chip says it: "600×1200". */
export const sizeKey = (m: Pick<Marble, "width_mm" | "height_mm">): string => `${m.width_mm}×${m.height_mm}`;

/** The sizes in a catalogue, each once, the smallest first. */
export function sizesOf(products: Marble[]): string[] {
  const seen = new Map<string, number>();
  for (const m of products) seen.set(sizeKey(m), m.width_mm * m.height_mm);
  return [...seen.entries()].sort((a, b) => a[1] - b[1] || a[0].localeCompare(b[0])).map(([key]) => key);
}

/** The colours the catalogue has, in the order of `lib/colours.ts`. */
export function coloursOf(products: Marble[]): string[] {
  const have = new Set(products.map((m) => m.colour).filter(Boolean));
  return TILE_COLOURS.map((c) => c.key).filter((k) => have.has(k));
}

/** The collections the catalogue has, each once, A to Z. */
export function collectionsOf(products: Marble[]): string[] {
  const names = new Set(products.map((m) => m.collection).filter(Boolean));
  return [...names].sort((a, b) => a.localeCompare(b, undefined, { sensitivity: "base", numeric: true }));
}

/** The products that pass every part of the filter (all of them for the empty filter). */
export function filterProducts(products: Marble[], f: ShopFilter): Marble[] {
  const bySearch = searchTiles(products, f.query);
  return bySearch.filter(
    (m) =>
      (f.section === "all" || m.surfaces.includes(f.section)) &&
      (f.finish === "all" || m.finish === f.finish) &&
      (f.size === "all" || sizeKey(m) === f.size) &&
      (f.colour === "all" || m.colour === f.colour) &&
      (f.collection === "all" || m.collection === f.collection),
  );
}

/** Whether anything narrows the list (the "Clear filters" button is for this). */
export const isFiltered = (f: ShopFilter): boolean =>
  f.section !== "all" || f.finish !== "all" || f.size !== "all" || f.colour !== "all" || f.collection !== "all" || f.query.trim() !== "";
