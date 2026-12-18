/** The kinds of <input> a key press types text into. A checkbox, a slider or a radio
 *  button keeps the focus after it is clicked, but nothing is typed into it. */
const TEXT_INPUTS = new Set([
  "", "text", "number", "search", "email", "password", "tel", "url", "date", "time", "datetime-local", "month", "week",
]);

/** Whether a key press belongs to a field the user is typing in, so a shortcut
 *  (Ctrl+Z, Backspace, Enter) must leave it alone.
 *
 *  Only fields that take text count. The shortcuts used to stop for any <input>:
 *  after ticking "Snap to edges" or moving the dot-size slider, the focus stayed on
 *  that control and Ctrl+Z / Ctrl+Y did nothing until the user clicked elsewhere. */
export function isTyping(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null;
  if (!el || typeof el.tagName !== "string") return false;
  if (el.isContentEditable) return true;
  const tag = el.tagName.toUpperCase();
  if (tag === "TEXTAREA" || tag === "SELECT") return true;
  if (tag !== "INPUT") return false;
  return TEXT_INPUTS.has(((el as HTMLInputElement).type || "").toLowerCase());
}

/** What an undo / redo key press asks for: Ctrl+Z, Ctrl+Y and Ctrl+Shift+Z (Cmd on a
 *  Mac); null for every other key, and while typing in a field (its own undo). */
export function undoRedoKey(e: KeyboardEvent): "undo" | "redo" | null {
  if (!(e.ctrlKey || e.metaKey) || e.altKey || isTyping(e.target)) return null;
  const key = e.key.toLowerCase();
  if (key === "z") return e.shiftKey ? "redo" : "undo";
  if (key === "y") return "redo";
  return null;
}

/** The key that opens the photo full screen (and leaves it): a plain F, never while typing and not
 *  with Ctrl / Cmd / Alt (Ctrl+F is the browser's find). */
export function fullscreenKey(e: KeyboardEvent): boolean {
  return e.key.toLowerCase() === "f" && !e.ctrlKey && !e.metaKey && !e.altKey && !e.repeat && !isTyping(e.target);
}
