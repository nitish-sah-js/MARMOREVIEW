/**
 * Who gets which page. Only the admin and the sellers use the app, each with an account:
 * a visitor gets the home page at the bare address and the sign-in page at any other, and a signed-in person the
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
  it("gets the home page at the bare address, with the way in, and nothing is asked for them", async () => {
    await openAt("");
    expect(await screen.findByRole("heading", { name: /Experience Every Tile Before You Buy/ })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Login" })).toHaveAttribute("href", "#login");
    expect(screen.getByRole("link", { name: "Try For Free" })).toHaveAttribute("href", "#signup");
    expect(screen.getByRole("img", { name: "MARMORVIEW" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Login to continue" })).toBeNull();
    await new Promise((r) => setTimeout(r, 20));
    expect(asked.filter((url) => url !== "/api/auth/me")).toEqual([]);
  });

  it("has Pricing, About Us and Contact Us in the bar, and the one button in the hero", async () => {
    await openAt("");
    const bar = await screen.findByRole("banner");
    for (const gone of ["Products", "Solutions", "Blogs"]) expect(within(bar).queryByText(gone)).toBeNull();
    expect(within(bar).getByRole("link", { name: "Pricing" })).toBeInTheDocument();
    expect(within(bar).getByRole("link", { name: "About Us" })).toBeInTheDocument();
    expect(within(bar).getByRole("link", { name: "Contact Us" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Book demo" })).toBeNull();
    expect(screen.getByRole("link", { name: "Try our visualizer" })).toBeInTheDocument();
  });

  it("gets the same screen for signing in and signing up, switched by the line under the form", async () => {
    await openAt("#login");
    expect(await screen.findByRole("heading", { name: /Showcase your products in real rooms/ })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "MARMORVIEW" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Create Account" }));
    expect(await screen.findByRole("heading", { name: "Create a seller account" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Showcase your products in real rooms/ })).toBeInTheDocument();
    expect(screen.getByLabelText(/^Your name/)).toBeRequired();
    expect(screen.getByLabelText(/^Company name/)).toBeRequired();
    expect(screen.queryByLabelText(/Shop name/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Login" }));
    expect(await screen.findByRole("heading", { name: "Login to continue" })).toBeInTheDocument();
  });

  it("will not create an account until the name and the company name are filled in", async () => {
    await openAt("#signup");
    await userEvent.type(await screen.findByLabelText(/Email Address/), "new@example.com");
    await userEvent.type(screen.getByLabelText(/^Password/), "a long enough password");
    const create = screen.getByRole("button", { name: "Create the account" });
    expect(create).toBeDisabled();
    await userEvent.type(screen.getByLabelText(/^Your name/), "Ana");
    expect(create).toBeDisabled();
    await userEvent.type(screen.getByLabelText(/^Company name/), "Ana Tiles");
    expect(create).toBeEnabled();
  });

  it("shows and hides the password", async () => {
    await openAt("#login");
    const field = await screen.findByLabelText(/^Password/);
    expect(field).toHaveAttribute("type", "password");
    await userEvent.click(screen.getByRole("button", { name: "Show the password" }));
    expect(field).toHaveAttribute("type", "text");
  });

  it("goes from the home page to the sign-in page and to the account form", async () => {
    await openAt("");
    await userEvent.click(await screen.findByRole("link", { name: "Login" }));
    expect(await screen.findByRole("heading", { name: "Login to continue" })).toBeInTheDocument();
    window.location.hash = "";
    await screen.findByRole("heading", { name: /Experience Every Tile Before You Buy/ });
    await userEvent.click(screen.getByRole("link", { name: "Try For Free" }));
    expect(await screen.findByRole("heading", { name: "Create a seller account" })).toBeInTheDocument();
  });

  it.each(["#login", "#seller", "#admin", `#room=${ROOM}&kind=wall`, "#tile=cccccccccccccccc"])(
    "gets the sign-in page at the address %j, and nothing is asked for them",
    async (hash) => {
      await openAt(hash);
      expect(await screen.findByRole("heading", { name: "Login to continue" })).toBeInTheDocument();
      await new Promise((r) => setTimeout(r, 20));
      expect(asked.filter((url) => url !== "/api/auth/me")).toEqual([]);
      expect(screen.queryByText(/room link/)).toBeNull();
    },
  );

  it("gets the room of the address once they have signed in", async () => {
    products = [tile];
    await openAt(`#room=${ROOM}&kind=wall`);
    await screen.findByRole("heading", { name: "Login to continue" });

    await userEvent.type(screen.getByLabelText(/Email Address/), "seller@example.com");
    await userEvent.type(screen.getByLabelText(/^Password/), "a long enough password");
    await userEvent.click(screen.getByRole("button", { name: "Login" }));

    await waitFor(() => expect(asked).toContain(`/api/rooms/${ROOM}/compose`));
    expect(screen.getByRole("button", { name: /Back to products/ })).toBeInTheDocument();
  });

  it("lands on the products after signing in at the sign-in address", async () => {
    products = [tile];
    await openAt("#login");
    await userEvent.type(await screen.findByLabelText(/Email Address/), "seller@example.com");
    await userEvent.type(screen.getByLabelText(/^Password/), "a long enough password");
    await userEvent.click(screen.getByRole("button", { name: "Login" }));

    expect(await screen.findByText("Aqua")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Login to continue" })).toBeNull();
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

  it("signs out from the top bar on every page, to the home page", async () => {
    for (const hash of ["", "#seller"]) {
      signedIn = true;
      const { unmount } = await openAt(hash);
      const bar = await screen.findByRole("banner");
      const button = await within(bar).findByRole("button", { name: "Sign out" });
      await userEvent.click(button);
      expect(await screen.findByRole("heading", { name: /Experience Every Tile Before You Buy/ })).toBeInTheDocument();
      expect(screen.queryByRole("button", { name: "Sign out" })).toBeNull();
      expect(asked).toContain("/api/auth/logout");
      unmount();
    }
  });
});
