import { describe, expect, it } from "vitest";
import { pushState, redoState, undoState, type Stacks } from "../lib/editHistory";

const empty: Stacks<string> = { past: [], future: [] };

describe("edit history", () => {
  it("redo brings back exactly what undo took", () => {
    const s = pushState(pushState(empty, "a"), "b");
    const u = undoState(s);
    expect(u).toEqual({ past: ["a"], future: ["b"] });
    expect(redoState(u)).toEqual(s);
  });

  it("undoing the only state is redoable", () => {
    const u = undoState(pushState(empty, "a"));
    expect(u.past).toEqual([]);
    expect(redoState(u).past).toEqual(["a"]);
  });

  it("several undos redo in order", () => {
    let s = ["a", "b", "c"].reduce(pushState, empty);
    s = undoState(undoState(s));
    expect(s.past).toEqual(["a"]);
    s = redoState(s);
    expect(s.past).toEqual(["a", "b"]);
    s = redoState(s);
    expect(s.past).toEqual(["a", "b", "c"]);
    expect(s.future).toEqual([]);
  });

  it("a new edit after an undo empties the redo stack", () => {
    const s = pushState(undoState(pushState(pushState(empty, "a"), "b")), "x");
    expect(s).toEqual({ past: ["a", "x"], future: [] });
    expect(redoState(s)).toBe(s);
  });

  it("undo and redo with nothing to do change nothing", () => {
    expect(undoState(empty)).toBe(empty);
    expect(redoState(empty)).toBe(empty);
  });
});
