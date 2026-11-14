/**
 * The customer page's top bar: the shop's page is at #shop, and the icon in the
 * top bar is how the shopkeeper gets there.
 */
import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";

beforeEach(() => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => ({
      ok: true,
      status: 200,
      statusText: "OK",
      json: async () => [],
    })),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("App", () => {
  it("has a shop icon on the customer page", () => {
    render(<App />);
    const link = screen.getByRole("link", { name: "Shop catalog" });
    expect(link).toHaveAttribute("href", "#shop");
  });

  it("has no shop icon on the shop page itself", () => {
    window.location.hash = "#shop";
    render(<App />);
    expect(screen.queryByRole("link", { name: "Shop catalog" })).not.toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Customer view" })).toBeInTheDocument();
    window.location.hash = "";
  });
});
