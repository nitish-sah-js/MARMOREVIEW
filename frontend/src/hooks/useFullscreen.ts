import { useCallback, useEffect, useState, type RefObject } from "react";

/**
 * An element shown full screen and back. The browser's own full screen where there is one;
 * where there is none (an iPhone) the element is only stretched over the page (`full` is
 * still true, the page puts it over everything), and Esc takes it back.
 */
export function useFullscreen(ref: RefObject<HTMLElement>) {
  const [native, setNative] = useState(false);
  const [stretched, setStretched] = useState(false);

  useEffect(() => {
    const onChange = () => setNative(!!ref.current && document.fullscreenElement === ref.current);
    document.addEventListener("fullscreenchange", onChange);
    return () => document.removeEventListener("fullscreenchange", onChange);
  }, [ref]);

  useEffect(() => {
    if (!stretched) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setStretched(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [stretched]);

  const toggle = useCallback(async () => {
    const el = ref.current;
    if (!el) return;
    if (document.fullscreenElement) {
      await document.exitFullscreen?.().catch(() => undefined);
      return;
    }
    if (stretched) {
      setStretched(false);
      return;
    }
    if (el.requestFullscreen) {
      try {
        await el.requestFullscreen();
        return;
      } catch {
        // refused (a frame that may not): stretch it over the page instead
      }
    }
    setStretched(true);
  }, [ref, stretched]);

  return { full: native || stretched, toggle };
}
