import { describe, expect, it } from "vitest";

import { RECENT_MAX, isStringArray, isTileView, pushRecent } from "../lib/recentTiles";
import { fullscreenKey } from "../lib/keys";

describe("the recently used tiles", () => {
  it("puts the newest first, once", () => {
    expect(pushRecent([], "a")).toEqual(["a"]);
    expect(pushRecent(["a", "b", "c"], "c")).toEqual(["c", "a", "b"]);
    expect(pushRecent(["a", "b"], "z")).toEqual(["z", "a", "b"]);
  });

  it("keeps only the last few", () => {
    let ids: string[] = [];
    for (let i = 0; i < RECENT_MAX + 4; i++) ids = pushRecent(ids, `t${i}`);
    expect(ids).toHaveLength(RECENT_MAX);
    expect(ids[0]).toBe(`t${RECENT_MAX + 3}`);
  });

  it("does not touch the list it was given", () => {
    const ids = ["a", "b"];
    pushRecent(ids, "b");
    expect(ids).toEqual(["a", "b"]);
  });

  it("knows what it may read back from the browser", () => {
    expect(isStringArray(["a"])).toBe(true);
    expect(isStringArray([1])).toBe(false);
    expect(isStringArray("a")).toBe(false);
    expect(isTileView("list")).toBe(true);
    expect(isTileView("grid")).toBe(true);
    expect(isTileView("cards")).toBe(false);
  });
});

describe("the full screen key", () => {
  const key = (init: KeyboardEventInit, target?: HTMLElement) => {
    const e = new KeyboardEvent("keydown", { bubbles: true, ...init });
    target?.dispatchEvent(e);
    return fullscreenKey(e);
  };

  it("is F, either case, and nothing else", () => {
    expect(key({ key: "f" })).toBe(true);
    expect(key({ key: "F" })).toBe(true);
    expect(key({ key: "g" })).toBe(false);
  });

  it("leaves Ctrl+F (find), Cmd+F, Alt+F and a held key alone", () => {
    expect(key({ key: "f", ctrlKey: true })).toBe(false);
    expect(key({ key: "f", metaKey: true })).toBe(false);
    expect(key({ key: "f", altKey: true })).toBe(false);
    expect(key({ key: "f", repeat: true })).toBe(false);
  });

  it("is not for a field the person is typing in", () => {
    const input = document.createElement("input");
    input.type = "search";
    document.body.append(input);
    expect(key({ key: "f" }, input)).toBe(false);
    const box = document.createElement("input");
    box.type = "checkbox";
    document.body.append(box);
    expect(key({ key: "f" }, box)).toBe(true);
    input.remove();
    box.remove();
  });
});
