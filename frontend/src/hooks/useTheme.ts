import { useCallback, useEffect } from "react";

import { isTheme, otherTheme, type Theme, THEME_KEY } from "../lib/theme";
import { useStored } from "./useStored";

/** The look of the app: light, or dark once a person chose it with `toggle` (kept in the browser: on this
 *  device, not per person, it is the screen's). The system's own look is not followed.
 *  The look is written on <html data-theme>, which every colour in the CSS reads. */
export function useTheme(): { theme: Theme; toggle: () => void } {
  const [theme, setTheme] = useStored<Theme>(THEME_KEY, "light", isTheme);

  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);

  const toggle = useCallback(() => setTheme(otherTheme(theme)), [setTheme, theme]);
  return { theme, toggle };
}
