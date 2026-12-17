/** The tiles laid on a room, as one line: "Floor: White, Grey · Wall: White". */
import type { Kind } from "../api";

const SURFACE: Record<Kind, string> = { floor: "Floor", wall: "Wall", countertop: "Countertop" };
const ORDER: Kind[] = ["floor", "wall", "countertop"];

export function tilesLine(tiles: { surface: Kind; name: string }[]): string {
  return ORDER.flatMap((surface) => {
    const names = tiles.filter((t) => t.surface === surface).map((t) => t.name);
    return names.length ? [`${SURFACE[surface]}: ${names.join(", ")}`] : [];
  }).join(" · ");
}
