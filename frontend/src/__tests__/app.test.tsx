/**
 * Who gets which page. Only the admin and the sellers use the app, each with an account:
 * a visitor gets the sign-in page whatever the address says, and a signed-in person the
 * page the address names, with the ways between the pages in the top bar.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { AuthProvider } from "../auth";

const ROOM = "aaaaaaaaaaaaaaaa";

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

const tile = {
  id: "cccccccccccccccc", name: "Aqua", image_url: "/files/marbles/c.jpg", width_mm: 600, height_mm: 600,
  finish: "polished", surfaces: ["floor", "wall"], owner_id: "u1", thickness_mm: 20, overhang_mm: 20,
  edge_profile: "square",
};

const room = {
  id: ROOM, image_url: `/files/rooms/${ROOM}.jpg`, width: 800, height: 600,
  scan: {
    status: "ok",
    surfaces: [{
      id: "wall-1", kind: "wall", label: "Wall 1", group: null, quad: [[0, 0], [10, 0], [10, 10], [0, 10]],
      width_mm: 1000, height_mm: 1000, offset_mm: [0, 0], splits: [], parts: {},
    }],
  },
};

const reply = (data: unknown, status = 200) =>
  ({
    ok: status < 400,
    status,
    statusText: "OK",
    json: async () => data,
  }) as unknown as Response;

/** Whether the server says somebody is signed in, and the products they have. */
let signedIn = false;
let products: (typeof tile)[] = [];
let asked: string[] = [];

beforeEach(() => {
  signedIn = false;
  products = [];
  asked = [];
  window.location.hash = "";
  URL.createObjectURL = vi.fn(() => "blob:preview");
  URL.revokeObjectURL = vi.fn();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string) => {
      const url = String(input);
      asked.push(url);
      if (url === "/api/auth/me") return signedIn ? reply(seller) : reply({ detail: "sign in first" }, 401);
      if (url === "/api/auth/login") {
        signedIn = true;
        return reply(seller);
      }
      if (url === "/api/auth/logout") {
        signedIn = false;
        return reply({ ok: true });
      }
      // the server asks for an account before it shows anybody's products
      if (url === "/api/marbles") return signedIn ? reply(products) : reply({ detail: "sign in first" }, 401);
      if (url === `/api/rooms/${ROOM}`) return reply(room);
      if (url.endsWith("/compose")) return reply({ image_url: "/files/renders/r.jpg" });
      return reply([]);
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

/** The page loaded at this address (set before the page exists, as in a browser: jsdom
 *  fires its `hashchange` a tick later). */
async function openAt(hash: string) {
  window.location.hash = hash;
  await new Promise((r) => setTimeout(r, 0));
  return render(
    <AuthProvider>
      <App />
    </AuthProvider>,
  );
}

describe("a visitor", () => {
  it.each(["", "#login", "#seller", "#admin", `#room=${ROOM}&kind=wall`, "#tile=cccccccccccccccc"])(
    "gets the sign-in page at the address %j, and nothing is asked for them",
    async (hash) => {
      await openAt(hash);
      expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
      await new Promise((r) => setTimeout(r, 20));
      expect(asked.filter((url) => url !== "/api/auth/me")).toEqual([]);
      expect(screen.queryByText(/room link/)).toBeNull();
    },
  );

  it("gets the room of the address once they have signed in", async () => {
    products = [tile];
    await openAt(`#room=${ROOM}&kind=wall`);
    await screen.findByRole("heading", { name: "Sign in" });

    await userEvent.type(screen.getByLabelText("Email"), "seller@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "a long enough password");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));

    await waitFor(() => expect(asked).toContain(`/api/rooms/${ROOM}/compose`));
    expect(screen.getByRole("button", { name: /Back to products/ })).toBeInTheDocument();
  });

  it("lands on the products after signing in at the sign-in address", async () => {
    products = [tile];
    await openAt("#login");
    await userEvent.type(await screen.findByLabelText("Email"), "seller@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "a long enough password");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByText("Aqua")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Sign in" })).toBeNull();
    expect(window.location.hash).toBe("");
  });
});

describe("a signed-in seller", () => {
  it("has the way to their own page in the top bar", async () => {
    signedIn = true;
    await openAt("");
    const link = await screen.findByRole("link", { name: "Your catalogue" });
    expect(link).toHaveAttribute("href", "#seller");
  });

  it("picks from their own products, and adds none here", async () => {
    signedIn = true;
    products = [tile];
    await openAt("");
    expect(await screen.findByText("Aqua")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Try my own tile" })).toBeNull();
  });

  it("is told where to add a tile when they have none", async () => {
    signedIn = true;
    await openAt("");
    const line = await screen.findByText(/No tiles here yet/);
    expect(within(line).getByRole("link", { name: "your catalogue" })).toHaveAttribute("href", "#seller");
  });

  it("signs out from the top bar on every page, to the sign-in page", async () => {
    for (const hash of ["", "#seller"]) {
      signedIn = true;
      const { unmount } = await openAt(hash);
      const bar = await screen.findByRole("banner");
      const button = await within(bar).findByRole("button", { name: "Sign out" });
      await userEvent.click(button);
      expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
      expect(within(bar).queryByRole("button", { name: "Sign out" })).toBeNull();
      expect(asked).toContain("/api/auth/logout");
      unmount();
    }
  });
});
