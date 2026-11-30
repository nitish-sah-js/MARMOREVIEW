/**
 * The customer page's top bar: the sign-in link, and the way to the seller's
 * own page and the admin's.
 */
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { AuthProvider } from "../auth";

const seller = {
  id: "u1",
  email: "seller@example.com",
  role: "seller" as const,
  display_name: "Ana",
  shop_name: "",
  is_active: true,
  created_at: "2026-01-01T00:00:00+00:00",
  last_login_at: null,
};

const reply = (data: unknown, status = 200) =>
  ({
    ok: status < 400,
    status,
    statusText: "OK",
    json: async () => data,
  }) as unknown as Response;

/** Whether the server says somebody is signed in. */
let signedIn = false;

beforeEach(() => {
  signedIn = false;
  window.location.hash = "";
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      if (String(url).startsWith("/api/auth/me")) {
        return signedIn ? reply(seller) : reply({ detail: "sign in first" }, 401);
      }
      return reply([]);
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

describe("App", () => {
  it("has a sign-in link on the customer page", async () => {
    render(
      <AuthProvider>
        <App />
      </AuthProvider>,
    );
    const link = await screen.findByRole("link", { name: "Sign in" });
    expect(link).toHaveAttribute("href", "#login");
  });

  it("has the seller's own page when signed in", async () => {
    signedIn = true;
    render(
      <AuthProvider>
        <App />
      </AuthProvider>,
    );
    const link = await screen.findByRole("link", { name: "Your catalogue" });
    expect(link).toHaveAttribute("href", "#seller");
  });

  it("signs out from the top bar on every page", async () => {
    for (const hash of ["", "#seller"]) {
      signedIn = true;
      window.location.hash = hash;
      const { unmount } = render(
        <AuthProvider>
          <App />
        </AuthProvider>,
      );
      const bar = await screen.findByRole("banner");
      const button = await within(bar).findByRole("button", { name: "Sign out" });
      signedIn = false;
      await userEvent.click(button);
      await within(bar).findByRole("link", { name: "Sign in" });
      expect(vi.mocked(fetch).mock.calls.some(([u, init]) => u === "/api/auth/logout" && init?.method === "POST")).toBe(true);
      unmount();
    }
  });

  it("asks to sign in on the seller's page", async () => {
    window.location.hash = "#seller";
    render(
      <AuthProvider>
        <App />
      </AuthProvider>,
    );
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
  });
});
