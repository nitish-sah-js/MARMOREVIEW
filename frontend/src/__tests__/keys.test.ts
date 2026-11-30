import { describe, expect, it } from "vitest";
import { isTyping, undoRedoKey } from "../lib/keys";

function input(type?: string): HTMLInputElement {
  const el = document.createElement("input");
  if (type) el.type = type;
  return el;
}

const press = (init: KeyboardEventInit, target?: Element) => {
  const e = new KeyboardEvent("keydown", { bubbles: true, ...init });
  if (target) Object.defineProperty(e, "target", { value: target });
  return e;
};

describe("shortcuts and the field in focus", () => {
  it("leaves the keys to a field that takes text", () => {
    for (const type of [undefined, "text", "number", "search", "email", "password"]) {
      expect(isTyping(input(type))).toBe(true);
    }
    expect(isTyping(document.createElement("textarea"))).toBe(true);
    expect(isTyping(document.createElement("select"))).toBe(true);
  });

  it("does not count a checkbox, a slider or a button as typing", () => {
    // they keep the focus after a click: Ctrl+Z used to be dead after ticking
    // "Snap to edges" or moving the dot-size slider
    for (const type of ["checkbox", "range", "radio", "button", "file", "color"]) {
      expect(isTyping(input(type))).toBe(false);
    }
    expect(isTyping(document.createElement("button"))).toBe(false);
    expect(isTyping(document.body)).toBe(false);
    expect(isTyping(null)).toBe(false);
  });

  it("reads Ctrl+Z as undo, Ctrl+Y and Ctrl+Shift+Z as redo", () => {
    expect(undoRedoKey(press({ key: "z", ctrlKey: true }))).toBe("undo");
    expect(undoRedoKey(press({ key: "Z", ctrlKey: true }))).toBe("undo"); // caps lock
    expect(undoRedoKey(press({ key: "y", ctrlKey: true }))).toBe("redo");
    expect(undoRedoKey(press({ key: "Z", ctrlKey: true, shiftKey: true }))).toBe("redo");
    expect(undoRedoKey(press({ key: "z", metaKey: true }))).toBe("undo"); // Cmd on a Mac
    expect(undoRedoKey(press({ key: "z" }))).toBeNull();
    expect(undoRedoKey(press({ key: "z", ctrlKey: true, altKey: true }))).toBeNull();
    expect(undoRedoKey(press({ key: "s", ctrlKey: true }))).toBeNull();
  });

  it("undoes from a checkbox or a slider in focus, not from a text field", () => {
    expect(undoRedoKey(press({ key: "z", ctrlKey: true }, input("checkbox")))).toBe("undo");
    expect(undoRedoKey(press({ key: "y", ctrlKey: true }, input("range")))).toBe("redo");
    expect(undoRedoKey(press({ key: "z", ctrlKey: true }, input("number")))).toBeNull();
  });
});
