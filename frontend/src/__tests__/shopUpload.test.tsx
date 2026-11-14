/**
 * The shop's page: the tiles the shop keeps for itself, and the catalog the
 * customers see.
 *
 * The requests are the only thing mocked: the shop key, the saved tiles and the
 * catalog all come from the API.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ShopUpload } from "../pages/ShopUpload";

const saved = {
  id: "t1",
  name: "Statuario",
  width_mm: 1200,
  height_mm: 600,
  finish: "polished",
  surfaces: ["floor"],
  image_url: "/files/tiles/t1.jpg",
};

/** Two products in the catalogue: one for the floor and the wall, one for a counter. */
const product = {
  id: "m1",
  name: "Nero Marquina",
  width_mm: 600,
  height_mm: 600,
  finish: "polished",
  surfaces: ["floor", "wall"],
  image_url: "/files/marbles/m1.jpg",
  source: "shop" as const,
};
const counter = {
  id: "m2",
  name: "Calacatta Gold",
  width_mm: 1200,
  height_mm: 600,
  finish: "honed",
  surfaces: ["countertop"],
  image_url: "/files/marbles/m2.jpg",
  source: "shop" as const,
};

const history = [
  {
    id: "e1",
    at: "2026-11-14T10:00:00+00:00",
    kind: "tile_saved" as const,
    what: 'Saved the tile "Statuario"',
    tile_id: "t1",
    image_url: "/files/tiles/t1.jpg",
    details: {},
  },
];

interface Call {
  url: string;
  method: string;
  body: string;
}

let calls: Call[] = [];

const reply = (data: unknown) =>
  ({
    ok: true,
    status: 200,
    statusText: "OK",
    json: async () => data,
  }) as unknown as Response;

beforeEach(() => {
  calls = [];
  // jsdom has no object URLs (the photo preview uses one)
  URL.createObjectURL = vi.fn(() => "blob:preview");
  URL.revokeObjectURL = vi.fn();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      calls.push({ url, method, body: (init?.body as string) ?? "" });
      if (url.startsWith("/api/marbles?all=true")) return reply([product, counter]);
      if (url.startsWith("/api/marbles/") && method === "PUT") {
        // the API takes the surfaces as a comma list and answers with a list
        const body = JSON.parse(init?.body as string);
        return reply({ ...product, ...body, surfaces: String(body.surfaces).split(",") });
      }
      if (url === "/api/shop/tiles" && method === "GET") return reply([saved]);
      if (url === "/api/shop/tiles" && method === "POST") return reply(saved);
      if (url === "/api/shop/history") return reply(history);
      if (url.endsWith("/publish")) {
        return reply({ ...saved, id: "m1", source: "shop", image_url: "/files/marbles/m1.jpg" });
      }
      return reply({ ok: true });
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("ShopUpload", () => {
  it("lists the shop's own tiles", async () => {
    render(<ShopUpload onChange={() => {}} />);
    expect(await screen.findByText("My tiles (1)")).toBeInTheDocument();
    expect(screen.getByText("Statuario")).toBeInTheDocument();
    expect(screen.getByText("1200×600 mm · polished")).toBeInTheDocument();
  });

  it("publishes a saved tile with the details in the form", async () => {
    const user = userEvent.setup();
    const changed = vi.fn();
    render(<ShopUpload onChange={changed} />);
    await screen.findByText("My tiles (1)");

    // the tile's details come up in the form, where they can be changed
    await user.click(screen.getByRole("button", { name: "Add Statuario to the catalog" }));
    expect(screen.getByDisplayValue("Statuario")).toBeInTheDocument();
    const width = screen.getByLabelText("Width (mm)") as HTMLInputElement;
    await user.clear(width);
    await user.type(width, "600");

    await user.click(screen.getByRole("button", { name: "Add to catalog" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/publish"))).toBe(true));
    const publish = calls.find((c) => c.url.endsWith("/publish")) as Call;
    expect(JSON.parse(publish.body)).toMatchObject({ name: "Statuario", width_mm: 600, height_mm: 600 });
    expect(changed).toHaveBeenCalled();
  });

  it("filters the tiles by section", async () => {
    const user = userEvent.setup();
    render(<ShopUpload onChange={() => {}} />);
    await screen.findByText("My tiles (1)");

    // every section to begin with
    expect(screen.getByText("Nero Marquina")).toBeInTheDocument();
    expect(screen.getByText("Calacatta Gold")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Countertop" }));
    expect(screen.queryByText("Nero Marquina")).not.toBeInTheDocument();
    expect(screen.getByText("Calacatta Gold")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Wall" }));
    expect(screen.getByText("Nero Marquina")).toBeInTheDocument();
    expect(screen.queryByText("Calacatta Gold")).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "All" }));
    expect(screen.getByText("Calacatta Gold")).toBeInTheDocument();
  });

  it("changes a product in the catalogue", async () => {
    const user = userEvent.setup();
    render(<ShopUpload onChange={() => {}} />);
    await screen.findByText("Nero Marquina");

    await user.click(screen.getByRole("button", { name: "Edit Nero Marquina" }));
    const name = screen.getByDisplayValue("Nero Marquina") as HTMLInputElement;
    await user.clear(name);
    await user.type(name, "Nero Marquina Extra");
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    const put = calls.find((c) => c.method === "PUT") as Call;
    expect(put.url).toContain("/api/marbles/m1");
    expect(JSON.parse(put.body).name).toBe("Nero Marquina Extra");
  });

  it("sends a catalogue tile to the room view", async () => {
    render(<ShopUpload onChange={() => {}} />);
    await screen.findByText("Nero Marquina");
    const link = screen.getByRole("link", { name: "See Nero Marquina in a room" });
    expect(link).toHaveAttribute("href", "#tile=m1");
  });

  it("shows what the shop changed on its photos", async () => {
    const user = userEvent.setup();
    render(<ShopUpload onChange={() => {}} />);
    await screen.findByText("My tiles (1)");

    expect(screen.queryByText('Saved the tile "Statuario"')).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show history" }));
    expect(await screen.findByText('Saved the tile "Statuario"')).toBeInTheDocument();
  });

  it("keeps a new tile in the shop's library instead of the catalog", async () => {
    const user = userEvent.setup();
    const changed = vi.fn();
    render(<ShopUpload onChange={changed} />);
    await screen.findByText("My tiles (1)");

    const file = new File(["x"], "slab.jpg", { type: "image/jpeg" });
    await user.upload(screen.getByLabelText("Choose slab photo"), file);
    await user.click(screen.getByRole("button", { name: "Save to my tiles" }));

    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url === "/api/shop/tiles")).toBe(true));
    const save = calls.find((c) => c.method === "POST" && c.url === "/api/shop/tiles") as Call;
    const form = save.body as unknown as FormData;
    expect(form.get("name")).toBe("slab");
    expect(form.get("width_mm")).toBe("1200");
    // nothing was published: the customers' catalog is untouched
    expect(calls.some((c) => c.url === "/api/marbles")).toBe(false);
    expect(changed).not.toHaveBeenCalled();
  });
});
