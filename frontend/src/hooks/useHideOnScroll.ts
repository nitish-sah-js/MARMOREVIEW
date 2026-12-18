import { useEffect, useState, type RefObject } from "react";

/** How far the page has to move, in px, before the bar answers (a finger's small jitters do not count). */
const STEP = 6;

/**
 * A bar that goes away when the page is scrolled down and comes back when it is scrolled up.
 * It is always shown near the top of the page and while something in it has the focus.
 * Also keeps `--bar-h` (the bar's height) on the page, for the first screen that slides under it.
 */
export function useHideOnScroll(bar: RefObject<HTMLElement>): boolean {
  const [hidden, setHidden] = useState(false);

  useEffect(() => {
    const el = bar.current;
    if (!el) return;
    const measure = () => document.documentElement.style.setProperty("--bar-h", `${el.offsetHeight}px`);
    measure();
    const watcher = typeof ResizeObserver === "undefined" ? null : new ResizeObserver(measure);
    watcher?.observe(el);

    let last = window.scrollY;
    let waiting = false;
    const onScroll = () => {
      if (waiting) return;
      waiting = true;
      requestAnimationFrame(() => {
        waiting = false;
        const y = Math.max(0, window.scrollY);
        if (y < el.offsetHeight) {
          setHidden(false); // at the top the bar is part of the page
          last = y;
        } else if (y - last > STEP) {
          setHidden(true);
          last = y;
        } else if (last - y > STEP) {
          setHidden(false);
          last = y;
        }
      });
    };
    const onFocus = () => setHidden(false);

    window.addEventListener("scroll", onScroll, { passive: true });
    el.addEventListener("focusin", onFocus);
    return () => {
      window.removeEventListener("scroll", onScroll);
      el.removeEventListener("focusin", onFocus);
      watcher?.disconnect();
    };
  }, [bar]);

  return hidden;
}
