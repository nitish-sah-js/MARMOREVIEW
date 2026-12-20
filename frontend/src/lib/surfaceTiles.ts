/**
 * Which tile is on which surface of the room.
 *
 * A kind ("wall") has one tile for all its surfaces and, on top of it, the surfaces that
 * have one of their own. A surface is named by its button's id (`surfaceGroups.ts`: a
 * surface, or a clad object as a whole), and "all" stands for every one of them.
 */
import type { ComposeLayer, EdgeSettings, Kind, Look, Marble, ScanSurface } from "../api";
import { surfaceTargets } from "./surfaceGroups";

/** A tile as it lies on a surface. */
export interface Laid {
  product: Marble;
  look: Look;
  /** Countertop-only room preview override; the product keeps its own defaults. */
  edge?: EdgeSettings;
}

export interface KindTiles {
  all: Laid | null;
  /** by target; null: that surface is bare although `all` has a tile */
  own: Record<string, Laid | null>;
}

export type RoomTiles = Partial<Record<Kind, KindTiles>>;

/** The order the kinds are drawn and kept in. */
export const ORDER: Kind[] = ["floor", "wall", "countertop"];

export function defaultLook(kind: Kind): Look {
  return {
    layout: kind === "countertop" ? "continuous" : "straight",
    grout_mm: 2,
    grout_color: "#d8d4cc",
    rotation_deg: 0,
  };
}

/** A countertop starts with the product's physical edge values. */
export function productEdge(product: Marble): EdgeSettings {
  return { thickness_mm: product.thickness_mm, overhang_mm: product.overhang_mm, edge_profile: product.edge_profile };
}

/** The tile on one surface (or, for "all", the one laid on all of them). */
export function tileOn(t: KindTiles | undefined, target: string): Laid | null {
  if (!t) return null;
  return target in t.own ? t.own[target] : t.all;
}

/** What "All walls" stands for now: the first tile there is, and whether the surfaces differ
 *  (another product, or one of them bare). */
export function overview(t: KindTiles | undefined, targets: string[]): { laid: Laid | null; mixed: boolean } {
  if (!targets.length) return { laid: t?.all ?? firstOwn(t), mixed: false };
  const tiles = targets.map((id) => tileOn(t, id));
  return {
    laid: tiles.find((l) => l) ?? null,
    mixed: new Set(tiles.map((l) => l?.product.id ?? null)).size > 1,
  };
}

function firstOwn(t: KindTiles | undefined): Laid | null {
  return Object.values(t?.own ?? {}).find((l) => l) ?? null;
}

/** A tile picked for one surface (the others keep theirs), or for all of them. */
export function layTile(t: KindTiles | undefined, at: string, laid: Laid): KindTiles {
  if (at === "all") return { all: laid, own: {} };
  return { all: t?.all ?? null, own: { ...t?.own, [at]: laid } };
}

function eachLaid(t: KindTiles, f: (l: Laid | null) => Laid | null): KindTiles {
  return { all: f(t.all), own: Object.fromEntries(Object.entries(t.own).map(([id, l]) => [id, f(l)])) };
}

/** The settings the tiled surfaces do not share: there is no one value to show for them. */
export function differing(t: KindTiles | undefined, targets: string[]): (keyof Look)[] {
  const looks = targets.flatMap((id) => tileOn(t, id)?.look ?? []);
  return (["layout", "grout_mm", "grout_color", "rotation_deg"] as const).filter((k) => looks.some((l) => l[k] !== looks[0][k]));
}

/** Another pattern, joint or slab edge for one surface, or for every tile laid on the kind:
 *  only what `change` names, each surface keeps its product and the rest of its look. */
export function changeTile(
  t: KindTiles | undefined, at: string, change: { look?: Partial<Look>; edge?: Partial<EdgeSettings> },
): KindTiles | undefined {
  const apply = (l: Laid | null): Laid | null => l && {
    ...l,
    look: { ...l.look, ...change.look },
    ...(change.edge ? { edge: { ...(l.edge ?? productEdge(l.product)), ...change.edge } } : {}),
  };
  if (!t) return t;
  if (at === "all") return eachLaid(t, apply);
  const now = tileOn(t, at);
  return now ? { ...t, own: { ...t.own, [at]: apply(now) } } : t;
}

/** The tile taken off one surface, or off all of them; undefined when none of `targets` (the
 *  surfaces the room has) keeps one. */
export function takeOff(t: KindTiles | undefined, at: string, targets: string[]): KindTiles | undefined {
  if (!t || at === "all") return undefined;
  const out = { ...t, own: { ...t.own, [at]: null } };
  return targets.some((id) => tileOn(out, id)) ? out : undefined;
}

/** The targets of a kind: its surfaces, a clad object as one. */
export function targetsOf(surfaces: ScanSurface[], kind: Kind): string[] {
  return surfaceTargets(surfaces.filter((s) => s.kind === kind)).map((t) => t.id);
}

/** The tiles without those of surfaces that are not in the scan (any more): a wall drawn later
 *  may get the same id, and must not come with a tile nobody picked for it. The same object
 *  when there are none. */
export function forScan(tiles: RoomTiles, surfaces: ScanSurface[]): RoomTiles {
  const out: RoomTiles = {};
  let dropped = false;
  for (const kind of ORDER) {
    const t = tiles[kind];
    if (!t) continue;
    const there = targetsOf(surfaces, kind);
    const own = Object.fromEntries(Object.entries(t.own).filter(([id]) => there.includes(id)));
    if (Object.keys(own).length === Object.keys(t.own).length) {
      out[kind] = t;
      continue;
    }
    dropped = true;
    if (t.all || Object.values(own).some((l) => l)) out[kind] = { ...t, own };
  }
  return dropped ? out : tiles;
}

/** A surface was saved again (`replaced`) and may have another id now: a wall clad as a box is
 *  `group:box-1`, a box made one wall a new `wall-N`. Its own tile goes with it; `to` says where it
 *  went, null when it is still itself (or nothing was replaced). */
export function carryTile(
  tiles: RoomTiles, before: ScanSurface[], after: ScanSurface[], replaced: string | undefined,
): { tiles: RoomTiles; to: { from: string; to: string } | null } {
  const was = before.find((s) => s.id === replaced);
  const kind = ORDER.find((k) => k === was?.kind);
  if (!was || !kind) return { tiles, to: null };
  const from = surfaceTargets(before).find((t) => t.surfaceIds.includes(was.id))!.id;
  const known = targetsOf(before, kind);
  const now = targetsOf(after, kind);
  const fresh = now.filter((id) => !known.includes(id));
  if (now.includes(from) || fresh.length !== 1) return { tiles, to: null };
  const to = { from, to: fresh[0] };
  const t = tiles[kind];
  if (!t || !(from in t.own)) return { tiles, to };
  const { [from]: own, ...rest } = t.own;
  return { tiles: { ...tiles, [kind]: { ...t, own: { ...rest, [to.to]: own } } }, to };
}

/** The catalogue was read again: every tile laid takes its product as it is now. The same
 *  object when none of them changed. */
export function freshProducts(tiles: RoomTiles, products: Marble[]): RoomTiles {
  let changed = false;
  const fresh = (l: Laid | null): Laid | null => {
    const product = l && products.find((p) => p.id === l.product.id);
    if (!l || !product || product === l.product) return l;
    changed = true;
    return { ...l, product };
  };
  const out: RoomTiles = {};
  for (const kind of ORDER) {
    const t = tiles[kind];
    if (t) out[kind] = eachLaid(t, fresh);
  }
  return changed ? out : tiles;
}

/** The tiles another photo starts with: its walls are not the old room's (`surfaces`), so each
 *  kind has one tile for all, the one its "All walls" showed. */
export function forNewRoom(tiles: RoomTiles, surfaces: ScanSurface[]): RoomTiles {
  const out: RoomTiles = {};
  for (const kind of ORDER) {
    const all = overview(tiles[kind], targetsOf(surfaces, kind)).laid;
    if (all) out[kind] = { all, own: {} };
  }
  return out;
}

/** What to render: per kind, one layer for the surfaces that share a tile and its look. */
export function composeLayersOf(surfaces: ScanSurface[], tiles: RoomTiles): ComposeLayer[] {
  const out: ComposeLayer[] = [];
  for (const kind of ORDER) {
    const found = surfaces.filter((s) => s.kind === kind);
    const tileOf = new Map(surfaceTargets(found).flatMap((t) => t.surfaceIds.map((id) => [id, tileOn(tiles[kind], t.id)] as const)));
    const layers = new Map<string, ComposeLayer>();
    for (const { id } of found) {
      const laid = tileOf.get(id);
      if (!laid) continue;
      const how = { marble_id: laid.product.id, ...laid.look, ...(kind === "countertop" ? laid.edge : {}) };
      const key = JSON.stringify(how);
      const same = layers.get(key);
      if (same) same.surface_ids.push(id);
      else layers.set(key, { surface_ids: [id], ...how });
    }
    out.push(...layers.values());
  }
  return out;
}
