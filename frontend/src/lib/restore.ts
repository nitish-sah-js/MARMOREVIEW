/**
 * The room's link (#room=…&share=…&kind=…&layers=…) and what it reopens with.
 *
 * A link carries the room, the kind being looked at and the layers (the tiles
 * and their look). A seller's share link carries a token too (`share=`): it lets
 * whoever opens it see the products laid on that room, and nothing else
 * (`backend/app/api/share.py`). Reopening it must not fail: the backend refuses a compose
 * whose product is not offered for the surface ("X is not offered for wall"),
 * so the kind is settled first and only products that offer it are considered.
 */
import type { EdgeSettings, Kind, Look, Marble } from "../api";
import { isEdgeProfile } from "./edgeProfiles";

/** A layer as kept in the room's link. */
export interface StoredLayer {
  k: Kind;
  p: string; // product id
  t: "all" | string;
  l: Look;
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
  /** The share token of a seller's share link (absent: an ordinary room link). */
  share?: string;
}

/** What a share token looks like (`secrets.token_urlsafe(32)` on the server). A link whose
 *  `share=` is anything else is read as an ordinary room link: like a token nobody issued. */
const SHARE_TOKEN = /^[A-Za-z0-9_-]{20,100}$/;

/** The room's link: the room and its layers, so a reload (or the link) reopens it.
 *  The skirting is written only when it is off, and the share token only when there is
 *  one, so a link with neither is what it always was. */
export function roomLink(roomId: string, kind: Kind, layers: StoredLayer[], skirting = true, share?: string): string {
  const token = share ? `&share=${share}` : "";
  const off = skirting ? "" : "&skirting=off";
  return `#room=${roomId}${token}&kind=${kind}${off}&layers=${encodeURIComponent(JSON.stringify(layers))}`;
}

const ROOM_LINK = /^#room=([0-9a-f]{16})(?:&share=([^&]*))?(?:&kind=(floor|wall|countertop))?(?:&skirting=([^&]*))?(?:&layers=(.*))?$/;

export function parseRoomLink(hash: string): (RoomLink & { skirting: boolean }) | null {
  const m = hash.match(ROOM_LINK);
  if (!m) return null;
  const kind = (m[3] as Kind | undefined) ?? null;
  const skirting = m[4] !== "off";
  const share = m[2] && SHARE_TOKEN.test(m[2]) ? { share: m[2] } : {}; // an ordinary link has no `share` key at all
  try {
    const layers = m[5] ? (JSON.parse(decodeURIComponent(m[5])) as StoredLayer[]) : [];
    return { id: m[1], kind, layers: Array.isArray(layers) ? layers : [], skirting, ...share };
  } catch {
    return { id: m[1], kind, layers: [], skirting, ...share };
  }
}

/** The kinds in the order a room's layers are kept in its link. */
const LINK_ORDER: Kind[] = ["floor", "wall", "countertop"];

/** A room view's layers (one per kind) as its link keeps them. */
export function storedLayers(
  layers: Partial<Record<Kind, { product: { id: string }; target: "all" | string; look: Look; edge?: EdgeSettings }>>,
): StoredLayer[] {
  return LINK_ORDER.flatMap((k) => {
    const l = layers[k];
    return l ? [{ k, p: l.product.id, t: l.target, l: l.look, e: l.edge }] : [];
  });
}

/**
 * A tile to open in the room view (#tile=<id>): the shopkeeper's way from the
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
 * The layers a link reopens with, skipping the ones whose tile is not offered
 * for their kind (the server would refuse them) or is not in this browser.
 */
export function restoreLayers(products: Marble[], layers: StoredLayer[]): Partial<Record<Kind, { product: Marble; look: Look; target: "all" | string; edge?: EdgeSettings }>> {
  const out: Partial<Record<Kind, { product: Marble; look: Look; target: "all" | string; edge?: EdgeSettings }>> = {};
  for (const s of layers) {
    const product = products.find((p) => p.id === s.p);
    if (!product) continue;
    if (!product.surfaces.includes(s.k)) continue; // not offered for that surface
    if (out[s.k]) continue; // one layer per kind
    out[s.k] = { product, look: s.l, target: s.t ?? "all", edge: edgeOf(s.e, product) };
  }
  return out;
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
