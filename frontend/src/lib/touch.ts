/** A finger, not a mouse, is this device's main pointer: a phone or a tablet. */
export function touchScreen(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia("(pointer: coarse)").matches;
}
