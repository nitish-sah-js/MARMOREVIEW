import type { Marble } from "../api";

export type TileSort = "new" | "old" | "az" | "za";

export const SORTS: { value: TileSort; label: string }[] = [
  { value: "new", label: "New products first" },
  { value: "old", label: "Old products first" },
  { value: "az", label: "Product name (A-Z)" },
  { value: "za", label: "Product name (Z-A)" },
];

/** The tiles whose name, finish, colour, collection or size holds every word typed (any case). Nothing typed: all of them. */
export function searchTiles(tiles: Marble[], query: string): Marble[] {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  if (words.length === 0) return tiles;
  return tiles.filter((t) => {
    const hay = `${t.name} ${t.finish} ${t.colour ?? ""} ${t.collection ?? ""} ${t.width_mm}x${t.height_mm} ${t.width_mm}×${t.height_mm}`.toLowerCase();
    return words.every((w) => hay.includes(w));
  });
}

/** The catalogue comes newest first (the server's order), so "new" keeps it and "old" turns it round. */
export function sortTiles(tiles: Marble[], sort: TileSort): Marble[] {
  const out = [...tiles];
  if (sort === "old") return out.reverse();
  if (sort === "az" || sort === "za") {
    const by = (a: Marble, b: Marble) => a.name.localeCompare(b.name, undefined, { sensitivity: "base", numeric: true });
    out.sort(sort === "az" ? by : (a, b) => by(b, a));
  }
  return out;
}
