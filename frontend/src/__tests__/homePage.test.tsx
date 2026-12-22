/**
 * The first screen once signed in: what it says (and no longer says), the top bar, and the two
 * ways a room is started from it: the seller's photo, by the usual upload, and one of the admin's
 * demo rooms, opened as a copy with nothing uploaded or scanned.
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

const demo = (id: string, name: string, category: string, shared = true) => ({
  id: id.repeat(16), name, category, shared, image_url: `/files/rooms/${id}.jpg`, width: 800, height: 600,
});
const copy = {
  id: "eeeeeeeeeeeeeeee", image_url: "/files/rooms/copy.jpg", width: 800, height: 600, preset: null, mine: true,
  scan: { status: "ok", surfaces: [{ id: "wall-1", kind: "wall", label: "Wall 1", splits: [], parts: {} }] },
};

let presets: ReturnType<typeof demo>[] = [];
let role = "seller";
let products: (typeof tile)[] = [];
let uploads: string[] = [];
let asked: string[] = [];

beforeEach(() => {
  products = [tile];
  role = "seller";
  presets = [demo("a", "Sunny kitchen", "Kitchen"), demo("b", "Grey bath", "Bathroom"), demo("c", "My own room", "", false)];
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
      if (url === "/api/auth/me") return reply({ ...seller, role });
      if (url === "/api/presets") return reply(presets);
      if (url.endsWith("/open")) return reply(copy);
      if (url === `/api/rooms/${copy.id}`) return reply(copy);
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

  it("opens a demo room as a copy: nothing is uploaded, and a wall tile is laid on a room of walls", async () => {
    await signedInHome();
    await userEvent.click(await screen.findByRole("button", { name: /Sunny kitchen/ }));
    await waitFor(() => expect(screen.getByAltText("Your room")).toHaveAttribute("src", copy.image_url));
    expect(asked).toContain(`/api/presets/${"a".repeat(16)}/open`);
    expect(uploads).toEqual([]);
    expect(window.location.hash).toContain(`#room=${copy.id}&kind=wall`);
  });

  it("shows the admin's rooms by kind of room, with how many there are, and not the seller's own", async () => {
    await signedInHome();
    const kinds = within(await screen.findByRole("tablist", { name: "Room types" }));
    expect(kinds.getAllByRole("tab").map((t) => t.textContent)).toEqual(["All2", "Kitchen1", "Bathroom1"]);
    expect(screen.queryByText("My own room")).toBeNull();
    await userEvent.click(kinds.getByRole("tab", { name: /Kitchen/ }));
    expect(screen.getByRole("button", { name: /Sunny kitchen/ })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Grey bath/ })).toBeNull();
  });

  it("opens no demo room while there is no tile to lay on it", async () => {
    products = [];
    await signedInHome();
    await userEvent.click(await screen.findByRole("button", { name: /Sunny kitchen/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Add a tile to your catalogue first");
    expect(asked.some((u) => u.endsWith("/open"))).toBe(false);
  });

  it("says so when no demo room was given yet, and sends the admin to where they are made", async () => {
    presets = [];
    const { unmount } = await signedInHome();
    expect(screen.getByText(/will appear here as soon as they are shared with you/)).toBeInTheDocument();
    unmount();
    role = "admin";
    await signedInHome();
    const demos = within(screen.getByRole("main")).getByRole("link", { name: "Demo rooms" });
    expect(demos).toHaveAttribute("href", "#demo-rooms");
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
