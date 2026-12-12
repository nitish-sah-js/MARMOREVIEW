/**
 * Reopening a room from its link.
 *
 * The backend refuses a compose whose product is not offered for the surface
 * ("X is not offered for wall"), so the link must not restore one: the room
 * would show an error instead of the room.
 */
import { describe, expect, it } from "vitest";

import type { Marble } from "../api";
import {
  parseRoomLink,
  parseTileLink,
  pickRestore,
  restoreLayers,
  roomLink,
  storedLayers,
  tileLink,
  type StoredLayer,
} from "../lib/restore";

const marble = (id: string, surfaces: Marble["surfaces"], name = id): Marble => ({
  id,
  name,
  width_mm: 600,
  height_mm: 600,
  finish: "polished",
  image_url: `/files/marbles/${id}.jpg`,
  surfaces,
  source: "seller",
  owner_id: null,
  thickness_mm: 20,
  overhang_mm: 20,
  edge_profile: "eased",
  source_px_per_mm: 1,
});

const floor = marble("f1", ["floor"], "Floor tile");
const wall = marble("w1", ["wall"], "Wall tile");
const both = marble("b1", ["floor", "wall"], "Floor and wall tile");
const counter = marble("c1", ["countertop"], "Countertop slab");

const look = { layout: "straight", grout_mm: 2, grout_color: "#d8d4cc", rotation_deg: 0 } as const;

describe("pickRestore", () => {
  it("keeps the link's tile when it is offered for the kind", () => {
    const choice = pickRestore([wall, floor], { id: "x", kind: "wall", layers: [] });
    expect(choice.product?.id).toBe("w1");
    expect(choice.kind).toBe("wall");
  });

  it("does not restore a tile that is not offered for the kind", () => {
    // The link names a floor tile for a wall.
    const choice = pickRestore([floor, wall], { id: "x", kind: "wall", layers: [] });
    expect(choice.product?.id).toBe("w1");
    expect(choice.kind).toBe("wall");
  });

  it("prefers the link's own tile over another one of the same kind", () => {
    const choice = pickRestore([wall, both], { id: "x", kind: "wall", layers: [] });
    expect(choice.product?.id).toBe("w1");
  });

  it("gives up when no tile is offered for the kind", () => {
    const choice = pickRestore([floor], { id: "x", kind: "wall", layers: [] });
    expect(choice.product).toBeNull();
    expect(choice.kind).toBeNull();
  });

  it("takes the kind from the first layer when the link names none", () => {
    const layers: StoredLayer[] = [{ k: "wall", p: "w1", t: "all", l: look }];
    const choice = pickRestore([floor, wall], { id: "x", kind: null, layers });
    expect(choice.product?.id).toBe("w1");
    expect(choice.kind).toBe("wall");
  });

  it("falls back to the tile's own kind when the link names none and has no layers", () => {
    const choice = pickRestore([counter], { id: "x", kind: null, layers: [] });
    expect(choice.product?.id).toBe("c1");
    expect(choice.kind).toBe("countertop");
  });
});

describe("restoreLayers", () => {
  it("skips a layer whose tile is not offered for its kind", () => {
    const layers: StoredLayer[] = [
      { k: "wall", p: "f1", t: "all", l: look }, // a floor tile on a wall
      { k: "floor", p: "f1", t: "all", l: look },
    ];
    const out = restoreLayers([floor, wall], layers);
    expect(out.wall).toBeUndefined();
    expect(out.floor?.product.id).toBe("f1");
  });

  it("skips a layer whose tile is not in this browser", () => {
    const layers: StoredLayer[] = [{ k: "wall", p: "gone", t: "all", l: look }];
    expect(restoreLayers([wall], layers).wall).toBeUndefined();
  });

  it("keeps a layer that fits", () => {
    const layers: StoredLayer[] = [{ k: "wall", p: "b1", t: "wall-1", l: look }];
    const out = restoreLayers([both], layers);
    expect(out.wall?.product.id).toBe("b1");
    expect(out.wall?.target).toBe("wall-1");
  });
});

describe("the room link", () => {
  it("round-trips", () => {
    const layers: StoredLayer[] = [{ k: "wall", p: "b1", t: "all", l: look }];
    const link = roomLink("0123456789abcdef", "wall", layers);
    expect(link.startsWith("#room=0123456789abcdef")).toBe(true);
    const parsed = parseRoomLink(link);
    expect(parsed?.id).toBe("0123456789abcdef");
    expect(parsed?.kind).toBe("wall");
    expect(parsed?.layers[0].p).toBe("b1");
  });

  it("survives a broken layers part", () => {
    const parsed = parseRoomLink("#room=0123456789abcdef&layers=not-json");
    expect(parsed?.id).toBe("0123456789abcdef");
    expect(parsed?.layers).toEqual([]);
  });

  it("is not a room link", () => {
    expect(parseRoomLink("#seller")).toBeNull();
    expect(parseRoomLink("")).toBeNull();
  });
});

describe("the room link's skirting", () => {
  const layers: StoredLayer[] = [{ k: "wall", p: "b1", t: "all", l: look }];
  const id = "0123456789abcdef";

  it("is today's string with the skirting on, and says so before the layers when it is off", () => {
    const today = `#room=${id}&kind=wall&layers=${encodeURIComponent(JSON.stringify(layers))}`;
    expect(roomLink(id, "wall", layers)).toBe(today);
    expect(roomLink(id, "wall", layers, true)).toBe(today);
    const off = roomLink(id, "wall", layers, false);
    expect(off).toBe(`#room=${id}&kind=wall&skirting=off&layers=${encodeURIComponent(JSON.stringify(layers))}`);
    expect(off.indexOf("&skirting=off")).toBeLessThan(off.indexOf("&layers="));
  });

  it("reads a link made before the stage as on, off as off, and anything else as on", () => {
    const old = `#room=${id}&kind=wall&layers=${encodeURIComponent(JSON.stringify(layers))}`;
    expect(parseRoomLink(old)?.skirting).toBe(true);
    expect(parseRoomLink(`#room=${id}`)?.skirting).toBe(true);
    expect(parseRoomLink(roomLink(id, "wall", layers, false))?.skirting).toBe(false);
    expect(parseRoomLink(`#room=${id}&kind=wall&skirting=off`)?.skirting).toBe(false);
    // a hand-edited value still opens the room, with the skirting on
    const banana = parseRoomLink(`#room=${id}&kind=wall&skirting=banana&layers=${encodeURIComponent(JSON.stringify(layers))}`);
    expect(banana?.id).toBe(id);
    expect(banana?.layers[0].p).toBe("b1");
    expect(banana?.skirting).toBe(true);
    expect(parseRoomLink(`#room=${id}&skirting=on`)?.skirting).toBe(true);
  });

  it("does not read the switch out of the layers' own text", () => {
    // a layer whose text holds "&skirting=off" (encoded, as roomLink writes it): the link says nothing of it
    const odd: StoredLayer[] = [{ k: "wall", p: "x&skirting=off", t: "all&skirting=off", l: look }];
    const on = parseRoomLink(roomLink(id, "wall", odd));
    expect(on?.skirting).toBe(true);
    expect(on?.layers).toEqual(odd);
    // and when it is really off, the layers are still whole
    const off = parseRoomLink(roomLink(id, "wall", odd, false));
    expect(off?.skirting).toBe(false);
    expect(off?.layers).toEqual(odd);
  });
});

describe("the share link", () => {
  const layers: StoredLayer[] = [{ k: "wall", p: "b1", t: "all", l: look }];
  const id = "0123456789abcdef";
  const token = "Ab_9-xYz0123456789abcdefghijklmnopqrstuvwx"; // 42 url-safe characters

  it("is the room link with the token after the room", () => {
    const link = roomLink(id, "wall", layers, true, token);
    expect(link).toBe(`#room=${id}&share=${token}&kind=wall&layers=${encodeURIComponent(JSON.stringify(layers))}`);
    expect(parseRoomLink(link)).toEqual({ id, kind: "wall", layers, skirting: true, share: token });
    const off = parseRoomLink(roomLink(id, "wall", layers, false, token));
    expect(off).toMatchObject({ share: token, skirting: false });
  });

  it("leaves an ordinary link exactly as it was: no share key at all", () => {
    expect(roomLink(id, "wall", layers, true, undefined)).toBe(roomLink(id, "wall", layers));
    const parsed = parseRoomLink(roomLink(id, "wall", layers));
    expect(parsed).toStrictEqual({ id, kind: "wall", layers, skirting: true });
    expect(parseRoomLink(`#room=${id}`)).toStrictEqual({ id, kind: null, layers: [], skirting: true });
  });

  it("reads a broken token as no token: the room link opens as an ordinary one", () => {
    expect(parseRoomLink(`#room=${id}&share=short&kind=wall`)).toStrictEqual({ id, kind: "wall", layers: [], skirting: true });
    expect(parseRoomLink(`#room=${id}&share=${token}!&kind=wall`)).toStrictEqual({ id, kind: "wall", layers: [], skirting: true });
    expect(parseRoomLink(`#room=${id}&share=&kind=wall`)?.share).toBeUndefined();
    // a broken layers part keeps the share
    expect(parseRoomLink(`#room=${id}&share=${token}&layers=not-json`)).toMatchObject({ share: token, layers: [] });
  });

  it("keeps the layers the room view has, in the link's order", () => {
    const wallLook = { ...look, layout: "staggered" as const };
    const edge = { thickness_mm: 30, overhang_mm: 10, edge_profile: "bevel" as const };
    const stored = storedLayers({
      countertop: { product: { id: "c1" }, target: "all", look, edge },
      floor: { product: { id: "f1" }, target: "all", look },
      wall: { product: { id: "w1" }, target: "wall-2", look: wallLook },
    });
    expect(stored.map((l) => [l.k, l.p, l.t])).toEqual([["floor", "f1", "all"], ["wall", "w1", "wall-2"], ["countertop", "c1", "all"]]);
    expect(stored[1].l).toEqual(wallLook);
    expect(stored[2].e).toEqual(edge);
    expect(storedLayers({})).toEqual([]);
  });
});

describe("the tile link", () => {
  it("names the tile and the section", () => {
    const link = tileLink("0123456789abcdef", "wall");
    expect(link).toBe("#tile=0123456789abcdef&kind=wall");
    const parsed = parseTileLink(link);
    expect(parsed?.id).toBe("0123456789abcdef");
    expect(parsed?.kind).toBe("wall");
  });

  it("works without a section", () => {
    const parsed = parseTileLink(tileLink("0123456789abcdef"));
    expect(parsed?.id).toBe("0123456789abcdef");
    expect(parsed?.kind).toBeNull();
  });

  it("is not a tile link", () => {
    expect(parseTileLink("#seller")).toBeNull();
    expect(parseTileLink("#room=0123456789abcdef")).toBeNull();
    expect(parseTileLink("")).toBeNull();
  });
});

describe("restoreLayers: the slab preview a link carries", () => {
  const counterLayer = (e: unknown): StoredLayer =>
    ({ k: "countertop", p: "c1", l: look, t: "all", e } as unknown as StoredLayer);

  it("keeps a valid preview", () => {
    const out = restoreLayers([counter], [counterLayer({ thickness_mm: 40, overhang_mm: 30, edge_profile: "full_bullnose" })]);
    expect(out.countertop?.edge).toEqual({ thickness_mm: 40, overhang_mm: 30, edge_profile: "full_bullnose" });
  });

  it("clamps what the server would refuse, so an old link still opens the room", () => {
    const out = restoreLayers([counter], [counterLayer({ thickness_mm: 500, overhang_mm: -3, edge_profile: "round" })]);
    // within the limits, and the product's own profile for an unknown one
    expect(out.countertop?.edge).toEqual({ thickness_mm: 100, overhang_mm: 0, edge_profile: "eased" });
    const broken = restoreLayers([counter], [counterLayer({ thickness_mm: "x", overhang_mm: null, edge_profile: 3 })]);
    expect(broken.countertop?.edge).toEqual({ thickness_mm: 20, overhang_mm: 20, edge_profile: "eased" });
  });
});
