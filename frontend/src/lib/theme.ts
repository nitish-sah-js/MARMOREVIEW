/** The two looks of the app. */
export type Theme = "light" | "dark";
/** What a person chose: a look, or the system's (nothing chosen yet). */
export type ThemeChoice = Theme | "system";

export const THEME_KEY = "mv.theme";

export const isThemeChoice = (v: unknown): v is ThemeChoice => v === "light" || v === "dark" || v === "system";

/** The look in force: the one chosen, else the system's. */
export function resolveTheme(choice: ThemeChoice, systemDark: boolean): Theme {
  if (choice === "light" || choice === "dark") return choice;
  return systemDark ? "dark" : "light";
}

export const otherTheme = (theme: Theme): Theme => (theme === "dark" ? "light" : "dark");
