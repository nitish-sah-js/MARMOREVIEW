/** Which surface of the room is under a point of the picture, and what its highlight looks like. */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import type { ScanSurface } from "../api";
import { buildSurfaceMap, highlightPixels, MAP_STEP, masksOfSeen, pieceAt, piecesOf, type Piece } from "../lib/surfaceMap";

const surface = (id: string, kind: ScanSurface["kind"], label: string, group: string | null = null): ScanSurface => ({
  id, kind, label, group, quad: [[0, 0], [1, 0], [1, 1], [0, 1]], width_mm: 1000, height_mm: 1000,
  offset_mm: [0, 0], splits: [], parts: {},
});

const W = 40;
const H = 30;
/** A mask that covers the rectangles [x0, y0, x1, y1). */
function mask(...rects: [number, number, number, number][]): Uint8Array {
  const m = new Uint8Array(W * H);
  for (const [x0, y0, x1, y1] of rects) for (let y = y0; y < y1; y++) m.fill(255, y * W + x0, y * W + x1);
  return m;
}
/** The middle of pixel (x, y), as fractions of the picture. */
const at = (x: number, y: number): [number, number] => [(x + 0.5) / W, (y + 0.5) / H];
const piece = (id: string, ...surfaceIds: string[]): Piece => ({ id, label: id, surfaceIds: surfaceIds.length ? surfaceIds : [id] });

describe("the pieces of a room", () => {
  it("are named as the buttons are, in the order they are drawn: floor, walls, boxes, countertops", () => {
    const found = piecesOf([
      surface("counter-1", "countertop", "Countertop 1"), surface("counter-1-edge", "counter_edge", "Edge"),
      surface("counter-1-edge2", "counter_edge", "Edge"), surface("wall-3", "wall", "Box 1 front", "box-1"),
      surface("wall-1", "wall", "Wall 1"), surface("wall-4", "wall", "Box 1 top", "box-1"), surface("floor", "floor", "Floor"),
    ]);
    expect(found).toEqual([
      { id: "floor", label: "Floor", surfaceIds: ["floor"] },
      { id: "wall-1", label: "Wall 1", surfaceIds: ["wall-1"] },
      { id: "group:box-1", label: "Box 1", surfaceIds: ["wall-3", "wall-4"] },
      { id: "counter-1", label: "Countertop 1", surfaceIds: ["counter-1", "counter-1-edge", "counter-1-edge2"] },
    ]);
  });
});

describe("the surface under a point", () => {
  const pieces = [piece("wall-1"), piece("group:box-1", "wall-3", "wall-4")];
  const masks = new Map([
    ["wall-1", mask([0, 0, 30, 20])], ["wall-3", mask([10, 10, 20, 20])], ["wall-4", mask([10, 8, 20, 10])],
  ]);
  const map = buildSurfaceMap(pieces, masks, W, H);

  it("is the one drawn last where two overlap, whichever face of a box it is", () => {
    expect(pieceAt(map, ...at(5, 5))).toBe("wall-1");
    expect(pieceAt(map, ...at(15, 15))).toBe("group:box-1");
    expect(pieceAt(map, ...at(15, 9))).toBe("group:box-1");
  });

  it("is none where nothing was found, and off the picture", () => {
    expect(pieceAt(map, ...at(35, 5))).toBeNull();
    for (const p of [[-0.01, 0.1], [0.1, -0.01], [1, 0.1], [0.1, 1], [1.2, 0.1], [NaN, 0.1]]) {
      expect(pieceAt(map, p[0], p[1])).toBeNull();
    }
  });

  it("does not know a surface whose mask did not arrive", () => {
    const some = buildSurfaceMap(pieces, new Map([["wall-1", masks.get("wall-1")!]]), W, H);
    expect(pieceAt(some, ...at(15, 15))).toBe("wall-1");
    expect(some.spots[1]).toBeNull();
  });

  it("puts the name well inside the surface, also when its middle is something else", () => {
    // an L: its centre of mass is off it
    const l = buildSurfaceMap([piece("wall-1")], new Map([["wall-1", mask([0, 0, 8, 30], [0, 22, 40, 30])]]), W, H);
    const spot = l.spots[0]!;
    expect(pieceAt(l, ...spot)).toBe("wall-1");
    for (const [dx, dy] of [[3, 0], [-3, 0], [0, 3], [0, -3]]) {
      expect(pieceAt(l, spot[0] + dx / W, spot[1] + dy / H)).toBe("wall-1");
    }
  });

  it("puts the name of a plain wall in its middle", () => {
    const one = buildSurfaceMap([piece("wall-1")], new Map([["wall-1", mask([4, 4, 36, 14])]]), W, H);
    expect(one.spots[0]![0]).toBeCloseTo(0.5, 1);
    expect(one.spots[0]![1]).toBeCloseTo(9 / H, 1);
  });
});

describe("the highlight", () => {
  const map = buildSurfaceMap([piece("wall-1"), piece("wall-2")],
    new Map([["wall-1", mask([0, 0, 20, 30])], ["wall-2", mask([20, 0, 40, 30])]]), W, H);
  const alpha = (px: Uint8ClampedArray, x: number, y: number) => px[(y * W + x) * 4 + 3];

  it("tints the asked surface, with a stronger line around it, and touches nothing else", () => {
    const px = highlightPixels(map, ["wall-2"]);
    expect(px.length).toBe(W * H * 4);
    expect(alpha(px, 10, 15)).toBe(0);
    expect(alpha(px, 19, 15)).toBe(0);
    expect(alpha(px, 30, 15)).toBeGreaterThan(0);
    expect(alpha(px, 30, 15)).toBeLessThan(128); // the tile stays to be seen
    expect(alpha(px, 20, 15)).toBeGreaterThan(alpha(px, 30, 15));
  });

  it("keeps the line between two surfaces lit together", () => {
    const px = highlightPixels(map, ["wall-1", "wall-2"]);
    expect(alpha(px, 19, 15)).toBeGreaterThan(alpha(px, 10, 15));
    expect(alpha(px, 20, 15)).toBeGreaterThan(alpha(px, 10, 15));
  });

  it("is nothing for a surface that is not there", () => {
    expect(highlightPixels(map, ["wall-9"]).every((v) => v === 0)).toBe(true);
  });
});

describe("the server's map of the room as it is drawn", () => {
  it("is one mask per surface, by the surface's place in the scan", () => {
    const seen = Uint8Array.from([0, MAP_STEP, 2 * MAP_STEP, 2 * MAP_STEP, 3 * MAP_STEP, 0]);
    const masks = masksOfSeen(seen, ["floor", "wall-1", "wall-2"]);
    expect([...masks.keys()]).toEqual(["floor", "wall-1", "wall-2"]);
    expect([...masks.get("floor")!]).toEqual([0, 255, 0, 0, 0, 0]);
    expect([...masks.get("wall-1")!]).toEqual([0, 0, 255, 255, 0, 0]);
    expect([...masks.get("wall-2")!]).toEqual([0, 0, 0, 0, 255, 0]);
  });

  it("reads a value a count or two off as the surface it is nearest, and no surface past the list", () => {
    const masks = masksOfSeen(Uint8Array.from([MAP_STEP + 2, 2 * MAP_STEP - 3, 3, 9 * MAP_STEP]), ["floor", "wall-1"]);
    expect([...masks.get("floor")!]).toEqual([255, 0, 0, 0]);
    expect([...masks.get("wall-1")!]).toEqual([0, 255, 0, 0]);
  });

  it("is asked of a route the server has", () => {
    const routes: string[] = JSON.parse(readFileSync(resolve(process.cwd(), "src/__fixtures__/routes.json"), "utf-8"));
    const hook = readFileSync(resolve(process.cwd(), "src/hooks/useSurfaceMap.ts"), "utf-8");
    expect(routes).toContain("GET /api/rooms/{X}/surface-map");
    expect(hook).toContain("`/api/rooms/${room.id}/surface-map?v=${version}`");
  });
});
