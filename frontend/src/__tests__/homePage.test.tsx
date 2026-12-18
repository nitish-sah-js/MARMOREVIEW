/**
 * The first screen once signed in: what it says (and no longer says), the top bar, and the two
 * ways a room is started from it (the seller's photo, a demo room), each by the usual upload.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { AuthProvider } from "../auth";

vi.mock("../lib/image", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../lib/image")>()),
  downscaleImage: vi.fn(async (f: Blob) => f),
}));

const seller = {
  id: "u1", email: "ana@gmail.com", role: "seller" as const, display_name: "Ana", shop_name: "Ana Tiles & Marble",
  phone: "", phone_is_whatsapp: false, is_active: true, created_at: "2026-01-01T00:00:00+00:00", last_login_at: null,
};
const tile = {
  id: "cccccccccccccccc", name: "Aqua", image_url: "/files/marbles/c.jpg", width_mm: 600, height_mm: 600,
  finish: "polished", surfaces: ["floor", "wall"], owner_id: "u1", thickness_mm: 20, overhang_mm: 20,
  edge_profile: "square",
};

const reply = (data: unknown, status = 200) =>
  ({ ok: status < 400, status, statusText: "x", json: async () => data, blob: async () => new Blob(["x"], { type: "image/jpeg" }) }) as unknown as Response;

let products: (typeof tile)[] = [];
let uploads: string[] = [];
let asked: string[] = [];

beforeEach(() => {
  products = [tile];
  uploads = [];
  asked = [];
  window.location.hash = "";
  URL.createObjectURL = vi.fn(() => "blob:room");
  URL.revokeObjectURL = vi.fn();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string, init?: RequestInit) => {
      const url = String(input);
      asked.push(url);
      if (url.startsWith("https://images.pexels.com/")) return reply({});
      if (url === "/api/auth/me") return reply(seller);
      if (url === "/api/auth/logout") return reply({ ok: true });
      if (url === "/api/marbles") return reply(products);
      if (url === "/api/rooms" && init?.method === "POST") {
        uploads.push(url);
        return reply({ detail: "no scan in this test" }, 503);
      }
      return reply([]);
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

async function signedInHome() {
  await new Promise((r) => setTimeout(r, 0));
  const view = render(
    <AuthProvider>
      <App />
    </AuthProvider>,
  );
  await screen.findByRole("heading", { name: /Transform Your Space/ });
  return view;
}

const photo = () => new File(["room"], "room.jpg", { type: "image/jpeg" });
const fileInput = (container: HTMLElement) => container.querySelector(".home-upload input") as HTMLInputElement;

describe("the first screen", () => {
  it("says what the design says, and none of what was taken out", async () => {
    await signedInHome();
    expect(screen.getByRole("heading", { level: 1 }).textContent).toBe("Let's Transform Your Space");
    expect(screen.getByText("Upload a picture of your room")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try our products in your room" })).toBeInTheDocument();
    expect(screen.getByText("Upload your room photo")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "No picture? Try our demo rooms instead" })).toBeInTheDocument();
    for (const gone of [
      /Select a room for/,
      /Tile & Marble Visualizer/,
      /Upload your room photo and see real tiles/,
      /Phone photo is enough/,
      /1,000\+ tiles, marble & granite/,
      /Panorama/,
      /Start visualizing/,
      /How it works/,
      /TileVista/,
    ]) {
      expect(screen.queryByText(gone)).toBeNull();
    }
  });

  it("has the logo, the company's name, the showroom button and Sign out in the bar", async () => {
    await signedInHome();
    const bar = screen.getByRole("banner");
    expect(within(bar).getByRole("img", { name: "MARMORVIEW" })).toBeInTheDocument();
    expect(within(bar).getByText("Ana Tiles & Marble")).toBeInTheDocument();
    expect(within(bar).queryByText("ana@gmail.com")).toBeNull(); // the company, not the email
    // the showroom is the seller's page; the old "Your catalogue" link is gone
    expect(within(bar).getByRole("link", { name: "Open Digital Showroom" })).toHaveAttribute("href", "#seller");
    expect(within(bar).queryByRole("link", { name: "Your catalogue" })).toBeNull();
    expect(within(bar).getByRole("button", { name: "Account menu" })).toBeInTheDocument(); // the way out is in it
  });

  it("falls back to the person's name, then the email, when there is no company", async () => {
    seller.shop_name = "";
    try {
      await signedInHome();
      expect(within(screen.getByRole("banner")).getByText("Ana")).toBeInTheDocument();
    } finally {
      seller.shop_name = "Ana Tiles & Marble";
    }
  });

  it("starts a room from the seller's photo, with their first floor tile", async () => {
    const { container } = await signedInHome();
    await userEvent.upload(fileInput(container), photo());
    await waitFor(() => expect(uploads).toHaveLength(1));
    expect(await screen.findByRole("button", { name: /Back to products/ })).toBeInTheDocument();
    expect(screen.getAllByText("Aqua").length).toBeGreaterThan(0); // the tile it starts with, laid and in the tray
  });

  it("asks for a tile first when there is none, and uploads nothing", async () => {
    products = [];
    const { container } = await signedInHome();
    await userEvent.upload(fileInput(container), photo());
    const note = await screen.findByRole("alert");
    expect(within(note).getByRole("link", { name: "your catalogue" })).toHaveAttribute("href", "#seller");
    expect(uploads).toEqual([]);
  });

  it("starts a room from a demo room: its photo is fetched and uploaded like the seller's own", async () => {
    await signedInHome();
    await userEvent.click(screen.getAllByRole("button", { name: /Use this room/ })[0]);
    await waitFor(() => expect(uploads).toHaveLength(1));
    expect(asked.some((u) => u.startsWith("https://images.pexels.com/"))).toBe(true);
  });

  it("shows the demo rooms of the chosen kind of room", async () => {
    await signedInHome();
    const kinds = within(screen.getByRole("tablist", { name: "Room types" }));
    await userEvent.click(kinds.getByRole("tab", { name: /Kitchen/ }));
    expect(kinds.getByRole("tab", { name: /Kitchen/ })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByText("Kitchen — Demo 01")).toBeInTheDocument();
    expect(screen.queryByText("Living Room — Demo 01")).toBeNull();
  });

  it("goes to the tiles from the second step, and back to the first screen by the logo", async () => {
    await signedInHome();
    await userEvent.click(screen.getByRole("button", { name: "Try our products in your room" }));
    expect(await screen.findByText("Aqua")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /Transform Your Space/ })).toBeNull();
    await userEvent.click(within(screen.getByRole("banner")).getByRole("link", { name: "MarmorView home" }));
    expect(await screen.findByRole("heading", { name: /Transform Your Space/ })).toBeInTheDocument();
  });
});
