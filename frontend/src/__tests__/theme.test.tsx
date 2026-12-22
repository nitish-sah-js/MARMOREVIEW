import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ThemeToggle } from "../components/ThemeToggle";
import { isTheme, otherTheme } from "../lib/theme";

it("knows the other look and what may be read back from the browser", () => {
  expect(otherTheme("dark")).toBe("light");
  expect(otherTheme("light")).toBe("dark");
  expect(isTheme("dark")).toBe(true);
  expect(isTheme("system")).toBe(false);
  expect(isTheme(null)).toBe(false);
});

describe("the light / dark button", () => {
  let store: Map<string, string>;

  beforeEach(() => {
    store = new Map();
    vi.stubGlobal("localStorage", {
      getItem: (k: string) => store.get(k) ?? null,
      setItem: (k: string, v: string) => void store.set(k, v),
      removeItem: (k: string) => void store.delete(k),
    });
    vi.stubGlobal("matchMedia", () => ({ matches: true, addEventListener: () => {}, removeEventListener: () => {} })); // a dark system
    delete document.documentElement.dataset.theme;
  });
  afterEach(() => {
    vi.unstubAllGlobals();
    delete document.documentElement.dataset.theme;
  });

  it("opens light when nothing was chosen, on a dark system too", () => {
    render(<ThemeToggle />);
    expect(document.documentElement.dataset.theme).toBe("light");
    expect(screen.getByRole("button", { name: "Switch to dark mode" })).toBeInTheDocument();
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

  it("opens in the look that was kept", () => {
    store.set("mv.theme", JSON.stringify("dark"));
    render(<ThemeToggle />);
    expect(document.documentElement.dataset.theme).toBe("dark");
  });

  it("ignores a value it did not write", () => {
    store.set("mv.theme", JSON.stringify("purple"));
    render(<ThemeToggle />);
    expect(document.documentElement.dataset.theme).toBe("light");
  });
});
