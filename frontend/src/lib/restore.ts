/**
 * The room's link (#room=…&kind=…&layers=…) and what it reopens with.
 *
 * A link carries the room, the kind being looked at and the layers (the tiles
 * and their look). Reopening it must not fail: the backend refuses a compose
 * whose product is not offered for the surface ("X is not offered for wall"),
 * so the kind is settled first and only products that offer it are considered.
 */
import type { EdgeSettings, Kind, Look, Marble } from "../api";
import { isEdgeProfile } from "./edgeProfiles";
import { defaultLook, ORDER, productEdge, type Laid, type RoomTiles } from "./surfaceTiles";

/** A tile as kept in the room's link: the one for all surfaces of a kind, or one surface's own. */
export interface StoredLayer {
  k: Kind;
  p: string; // product id; "": this surface was left bare
  t: "all" | string;
  l?: Look;
  e?: EdgeSettings; // countertop edge preview override
}

/** What a room link holds. */
export interface RoomLink {
  id: string;
  kind: Kind | null;
  layers: StoredLayer[];
  /** The skirting is on, unless the link says `&skirting=off` (any other value, or none: on).
   *  Optional so a link built by hand (a test's) stands; `parseRoomLink` always says. */
  skirting?: boolean;
}

/** The room's link: the room and its layers, so a reload (or the link) reopens it.
 *  The skirting is written only when it is off, so a link with it on is what it always was. */
export function roomLink(roomId: string, kind: Kind, layers: StoredLayer[], skirting = true): string {
  const off = skirting ? "" : "&skirting=off";
  return `#room=${roomId}&kind=${kind}${off}&layers=${encodeURIComponent(JSON.stringify(layers))}`;
}

const ROOM_LINK = /^#room=([0-9a-f]{16})(?:&kind=(floor|wall|countertop))?(?:&skirting=([^&]*))?(?:&layers=(.*))?$/;

export function parseRoomLink(hash: string): (RoomLink & { skirting: boolean }) | null {
  const m = hash.match(ROOM_LINK);
  if (!m) return null;
  const kind = (m[2] as Kind | undefined) ?? null;
  const skirting = m[3] !== "off";
  try {
    const layers = m[4] ? (JSON.parse(decodeURIComponent(m[4])) as StoredLayer[]) : [];
    return { id: m[1], kind, layers: Array.isArray(layers) ? layers : [], skirting };
  } catch {
    return { id: m[1], kind, layers: [], skirting };
  }
}

/**
 * A tile to open in the room view (#tile=<id>): the seller's way from their
 * catalogue to see a tile in a room photo.
 */
export function tileLink(id: string, kind?: Kind): string {
  return kind ? `#tile=${id}&kind=${kind}` : `#tile=${id}`;
}

export function parseTileLink(hash: string): { id: string; kind: Kind | null } | null {
  const m = hash.match(/^#tile=([0-9a-f]{16})(?:&kind=(floor|wall|countertop))?$/);
  if (!m) return null;
  return { id: m[1], kind: (m[2] as Kind | undefined) ?? null };
}

/** The product and kind a link reopens with, or nothing if no tile fits. */
export interface RestoreChoice {
  product: Marble | null;
  kind: Kind | null;
  layers: StoredLayer[];
}

/**
 * The product and kind a room link reopens with.
 *
 * The kind is settled first (the link's, else the first layer's), and only the
 * products that are offered for it are considered: a tile that is not offered
 * for the surface is refused by the server, so the room would show an error
 * instead of the room.
 */
export function pickRestore(mine: Marble[], link: RoomLink): RestoreChoice {
  const first = link.layers.map((l) => ({ l, p: mine.find((m) => m.id === l.p) })).find((x) => x.p);
  const wanted = link.kind ?? (first ? first.l.k : null);
  const usable = wanted ? mine.filter((m) => m.surfaces.includes(wanted)) : mine;
  const product =
    (first?.p && usable.some((m) => m.id === first.p!.id) ? first.p : undefined) ?? usable[0] ?? null;
  if (!product) return { product: null, kind: null, layers: [] };
  const kind = (wanted ?? (product.surfaces[0] as Kind)) as Kind;
  if (!product.surfaces.includes(kind)) return { product: null, kind: null, layers: [] };
  return { product, kind, layers: link.layers };
}

/**
 * The tiles a link reopens with, skipping the ones that are not offered for their kind
 * (the server would refuse them) or are not in this browser.
 */
export function restoreTiles(products: Marble[], layers: StoredLayer[]): RoomTiles {
  const out: RoomTiles = {};
  for (const s of layers) {
    const at = s.t ?? "all";
    const product = products.find((p) => p.id === s.p);
    if (s.p === "" ? at === "all" : !product?.surfaces.includes(s.k)) continue;
    const kind = (out[s.k] ??= { all: null, own: {} });
    if (at === "all" ? kind.all : at in kind.own) continue; // one tile each
    const laid: Laid | null = product
      ? { product, look: s.l ?? defaultLook(s.k), ...edgeFor(s, product) }
      : null;
    if (at === "all") kind.all = laid;
    else kind.own[at] = laid;
  }
  return out;
}

/** The tiles as the link keeps them: per kind the one for all, then each surface's own. */
export function storeTiles(tiles: RoomTiles): StoredLayer[] {
  return ORDER.flatMap((k) => {
    const t = tiles[k];
    if (!t) return [];
    const entry = (at: string, l: Laid): StoredLayer => ({ k, p: l.product.id, t: at, l: l.look, e: l.edge });
    return [
      ...(t.all ? [entry("all", t.all)] : []),
      ...Object.entries(t.own).flatMap(([id, l]) => (l ? [entry(id, l)] : t.all ? [{ k, p: "", t: id }] : [])),
    ];
  });
}

function edgeFor(s: StoredLayer, product: Marble): { edge?: EdgeSettings } {
  const edge = edgeOf(s.e, product) ?? (s.k === "countertop" ? productEdge(product) : undefined);
  return edge ? { edge } : {};
}

/** A link's slab preview, within what the server accepts (thickness 12-100 mm,
 *  overhang 0-40 mm, a known profile): an old or hand-edited link must not make
 *  every compose fail. A value it cannot use falls back to the product's. */
function edgeOf(e: EdgeSettings | undefined, product: Marble): EdgeSettings | undefined {
  if (!e) return undefined;
  const mm = (v: unknown, min: number, max: number, fallback: number) =>
    typeof v === "number" && Number.isFinite(v) ? Math.min(max, Math.max(min, v)) : fallback;
  return {
    thickness_mm: mm(e.thickness_mm, 12, 100, product.thickness_mm),
    overhang_mm: mm(e.overhang_mm, 0, 40, product.overhang_mm),
    edge_profile: isEdgeProfile(e.edge_profile) ? e.edge_profile : product.edge_profile,
  };
}
