import { useCallback, useEffect, useState } from "react";

import { isThemeChoice, otherTheme, resolveTheme, type Theme, type ThemeChoice, THEME_KEY } from "../lib/theme";
import { useStored } from "./useStored";

const query = () => (typeof window.matchMedia === "function" ? window.matchMedia("(prefers-color-scheme: dark)") : null);

/** The look of the app: light or dark. A choice made with `toggle` is kept in the browser (on this device,
 *  not per person: it is the screen's); with none the system's look is followed, also when it changes.
 *  The look is written on <html data-theme>, which every colour in the CSS reads. */
export function useTheme(): { theme: Theme; toggle: () => void } {
  const [choice, setChoice] = useStored<ThemeChoice>(THEME_KEY, "system", isThemeChoice);
  const [systemDark, setSystemDark] = useState(() => query()?.matches ?? false);

  useEffect(() => {
    const q = query();
    if (!q) return;
    const on = () => setSystemDark(q.matches);
    on();
    q.addEventListener("change", on);
    return () => q.removeEventListener("change", on);
  }, []);

  const theme = resolveTheme(choice, systemDark);
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  const toggle = useCallback(() => setChoice(otherTheme(theme)), [setChoice, theme]);
  return { theme, toggle };
}
