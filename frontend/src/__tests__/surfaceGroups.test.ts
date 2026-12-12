import { describe, expect, it } from "vitest";
import type { ScanSurface } from "../api";
import { groupLabel, isGroupTarget, surfaceTargets, targetIds } from "../lib/surfaceGroups";

const surface = (id: string, label: string, group: string | null = null): ScanSurface => ({
  id, kind: "wall", label, group, quad: [[0, 0], [1, 0], [1, 1], [0, 1]], width_mm: 1000, height_mm: 1000,
  offset_mm: [0, 0], splits: [], parts: {},
});

const walls = [
  surface("wall-1", "Wall 1"),
  surface("wall-2", "Wall 2"),
  surface("wall-3", "Box 1 front", "box-1"),
  surface("wall-4", "Box 1 side", "box-1"),
  surface("wall-5", "Box 1 top", "box-1"),
];

describe("surface groups", () => {
  it("shows the faces of one clad object as one chip", () => {
    expect(surfaceTargets(walls)).toEqual([
      { id: "wall-1", label: "Wall 1", surfaceIds: ["wall-1"] },
      { id: "wall-2", label: "Wall 2", surfaceIds: ["wall-2"] },
      { id: "group:box-1", label: "Box 1", surfaceIds: ["wall-3", "wall-4", "wall-5"] },
    ]);
  });

  it("resolves a target to the surfaces it stands for", () => {
    expect(targetIds(walls, "all")).toEqual(["wall-1", "wall-2", "wall-3", "wall-4", "wall-5"]);
    expect(targetIds(walls, "wall-2")).toEqual(["wall-2"]);
    expect(targetIds(walls, "group:box-1")).toEqual(["wall-3", "wall-4", "wall-5"]);
  });

  it("names nothing when the surface or the object is gone", () => {
    expect(targetIds(walls, "wall-9")).toEqual([]);
    expect(targetIds(walls, "group:box-2")).toEqual([]);
    // a face named on its own (an old room link) no longer has a chip of its own
    expect(targetIds(walls, "wall-4")).toEqual([]);
  });

  it("labels an object from its group id", () => {
    expect(groupLabel("box-12")).toBe("Box 12");
    expect(isGroupTarget("group:box-1")).toBe(true);
    expect(isGroupTarget("wall-1")).toBe(false);
  });
});
