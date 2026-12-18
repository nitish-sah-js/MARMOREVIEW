import { useTheme } from "../hooks/useTheme";
import { MoonIcon, SunIcon } from "./icons";

/** Light or dark: a round button in the bar. Its name says what a press does. */
export function ThemeToggle() {
  const { theme, toggle } = useTheme();
  const to = theme === "dark" ? "light" : "dark";
  return (
    <button type="button" className="theme-toggle" onClick={toggle} aria-label={`Switch to ${to} mode`}
      title={`Switch to ${to} mode`}>
      {theme === "dark" ? <SunIcon /> : <MoonIcon />}
    </button>
  );
}
