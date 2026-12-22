/** The two looks of the app. It opens in the light one until a person chooses. */
export type Theme = "light" | "dark";

export const THEME_KEY = "mv.theme";

export const isTheme = (v: unknown): v is Theme => v === "light" || v === "dark";

export const otherTheme = (theme: Theme): Theme => (theme === "dark" ? "light" : "dark");
