import type { Kind, Marble, Room } from "../api";
import { ORDER } from "./surfaceTiles";

/** The tile a room starts with: the first floor tile, else the first wall tile, else the first
 *  countertop; of the kinds the room has, when it is known. The room view's tray changes it. */
export function startingTile(products: Marble[], room?: Room): { product: Marble; kind: Kind } | null {
  const inRoom = ORDER.filter((kind) => room?.scan.surfaces.some((s) => s.kind === kind));
  for (const kind of [...inRoom, ...ORDER]) {
    const product = products.find((p) => p.surfaces.includes(kind));
    if (product) return { product, kind };
  }
  return null;
}
