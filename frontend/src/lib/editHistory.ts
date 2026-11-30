/**
 * The editor's undo / redo stacks. `past` ends with the current state; `future` ends with
 * the state Redo brings back next. A new edit empties `future`.
 */
export interface Stacks<T> {
  past: T[];
  future: T[];
}

/** A new state: it becomes current and nothing is left to redo. */
export function pushState<T>(s: Stacks<T>, entry: T): Stacks<T> {
  return { past: [...s.past, entry], future: [] };
}

/** Step back: the current state goes to the redo stack. */
export function undoState<T>(s: Stacks<T>): Stacks<T> {
  if (!s.past.length) return s;
  return { past: s.past.slice(0, -1), future: [...s.future, s.past[s.past.length - 1]] };
}

/** Step forward: the last undone state is current again. */
export function redoState<T>(s: Stacks<T>): Stacks<T> {
  if (!s.future.length) return s;
  return { past: [...s.past, s.future[s.future.length - 1]], future: s.future.slice(0, -1) };
}
