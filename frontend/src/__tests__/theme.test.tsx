import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ThemeToggle } from "../components/ThemeToggle";
import { isThemeChoice, otherTheme, resolveTheme } from "../lib/theme";

describe("the look in force", () => {
  it("is the one chosen, else the system's", () => {
    expect(resolveTheme("dark", false)).toBe("dark");
    expect(resolveTheme("light", true)).toBe("light");
    expect(resolveTheme("system", true)).toBe("dark");
    expect(resolveTheme("system", false)).toBe("light");
  });

  it("knows the other look and what may be read back from the browser", () => {
    expect(otherTheme("dark")).toBe("light");
    expect(otherTheme("light")).toBe("dark");
    expect(isThemeChoice("system")).toBe(true);
    expect(isThemeChoice("blue")).toBe(false);
    expect(isThemeChoice(null)).toBe(false);
  });
});

describe("the light / dark button", () => {
  let store: Map<string, string>;
  let systemDark: boolean;
  let listeners: Array<() => void>;

  beforeEach(() => {
    store = new Map();
    systemDark = false;
    listeners = [];
    vi.stubGlobal("localStorage", {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => void store.set(k, v),
      removeItem: (k: string) => void store.delete(k),
    });
    vi.stubGlobal("matchMedia", () => ({
      get matches() { return systemDark; },
      addEventListener: (_: string, f: () => void) => void listeners.push(f),
      removeEventListener: (_: string, f: () => void) => void (listeners = listeners.filter((x) => x !== f)),
    }));
    delete document.documentElement.dataset.theme;
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    delete document.documentElement.dataset.theme;
  });

  it("follows the system when nothing was chosen, and offers the other look", () => {
    systemDark = true;
    render(<ThemeToggle />);
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(screen.getByRole("button", { name: "Switch to light mode" })).toBeInTheDocument();
  });

  it("switches the look, writes it on the page and keeps it", async () => {
    render(<ThemeToggle />);
    expect(document.documentElement.dataset.theme).toBe("light");
    await userEvent.click(screen.getByRole("button", { name: "Switch to dark mode" }));
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(JSON.parse(store.get("mv.theme")!)).toBe("dark");
    expect(screen.getByRole("button", { name: "Switch to light mode" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Switch to light mode" }));
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(JSON.parse(store.get("mv.theme")!)).toBe("light");
  });

  it("opens in the look that was kept, whatever the system is", () => {
    store.set("mv.theme", JSON.stringify("light"));
    systemDark = true;
    render(<ThemeToggle />);
    expect(document.documentElement.dataset.theme).toBe("light");
  });

  it("ignores a value it did not write", () => {
    store.set("mv.theme", JSON.stringify("purple"));
    render(<ThemeToggle />);
    expect(document.documentElement.dataset.theme).toBe("light");
  });

  it("follows the system when it changes, until a look is chosen", async () => {
    render(<ThemeToggle />);
    expect(document.documentElement.dataset.theme).toBe("light");
    systemDark = true;
    act(() => listeners.forEach((f) => f()));
    expect(document.documentElement.dataset.theme).toBe("dark");
    await userEvent.click(screen.getByRole("button", { name: "Switch to light mode" }));
    systemDark = false;
    systemDark = true;
    act(() => listeners.forEach((f) => f()));
    expect(document.documentElement.dataset.theme).toBe("light"); // the chosen look stays
  });
});
