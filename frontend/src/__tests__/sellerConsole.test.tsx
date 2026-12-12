/**
 * The seller's page: the tiles the seller keeps for themselves, and the
 * catalogue they offer.
 *
 * The requests are the only thing mocked: the saved tiles, the catalogue and the
 * history all come from the API.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SellerConsole } from "../pages/SellerConsole";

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
  source: "seller" as const,
};
const counter = {
  id: "m2",
  name: "Calacatta Gold",
  width_mm: 1200,
  height_mm: 600,
  finish: "honed",
  surfaces: ["countertop"],
  image_url: "/files/marbles/m2.jpg",
  source: "seller" as const,
  // the slab's own edge, as the shop set it (a profile beyond square and eased:
  // editing the product must keep it)
  thickness_mm: 30,
  overhang_mm: 25,
  edge_profile: "half_bullnose" as const,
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
      if (url === "/api/marbles" && method === "GET") return reply([product, counter]);
      if (url.startsWith("/api/marbles/") && method === "PUT") {
        // the API takes the surfaces as a comma list and answers with a list
        const body = JSON.parse(init?.body as string);
        return reply({ ...product, ...body, surfaces: String(body.surfaces).split(",") });
      }
      if (url === "/api/seller/tiles" && method === "GET") return reply([saved]);
      if (url === "/api/seller/tiles" && method === "POST") return reply(saved);
      if (url === "/api/seller/history") return reply(history);
      if (url.endsWith("/publish")) {
        return reply({ ...saved, id: "m1", source: "seller", image_url: "/files/marbles/m1.jpg" });
      }
      return reply({ ok: true });
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("SellerConsole", () => {
  it("lists the shop's own tiles", async () => {
    render(<SellerConsole onChange={() => {}} />);
    expect(await screen.findByText("My tiles (1)")).toBeInTheDocument();
    expect(screen.getByText("Statuario")).toBeInTheDocument();
    expect(screen.getByText("1200×600 mm · polished")).toBeInTheDocument();
  });

  it("publishes a saved tile with the details in the form", async () => {
    const user = userEvent.setup();
    const changed = vi.fn();
    render(<SellerConsole onChange={changed} />);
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
    render(<SellerConsole onChange={() => {}} />);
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
    render(<SellerConsole onChange={() => {}} />);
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
    render(<SellerConsole onChange={() => {}} />);
    await screen.findByText("Nero Marquina");
    const link = screen.getByRole("link", { name: "See Nero Marquina in a room" });
    expect(link).toHaveAttribute("href", "#tile=m1");
  });

  it("shows what the shop changed on its photos", async () => {
    const user = userEvent.setup();
    render(<SellerConsole onChange={() => {}} />);
    await screen.findByText("My tiles (1)");

    expect(screen.queryByText('Saved the tile "Statuario"')).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Show history" }));
    expect(await screen.findByText('Saved the tile "Statuario"')).toBeInTheDocument();
  });

  it("keeps a new tile in the shop's library instead of the catalog", async () => {
    const user = userEvent.setup();
    const changed = vi.fn();
    render(<SellerConsole onChange={changed} />);
    await screen.findByText("My tiles (1)");

    const file = new File(["x"], "slab.jpg", { type: "image/jpeg" });
    await user.upload(screen.getByLabelText("Choose slab photo"), file);
    await user.click(screen.getByRole("button", { name: "Save to my tiles" }));

    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url === "/api/seller/tiles")).toBe(true));
    const save = calls.find((c) => c.method === "POST" && c.url === "/api/seller/tiles") as Call;
    const form = save.body as unknown as FormData;
    expect(form.get("name")).toBe("slab");
    expect(form.get("width_mm")).toBe("1200");
    // nothing was published: the catalogue is untouched
    expect(calls.some((c) => c.method === "POST" && c.url === "/api/marbles")).toBe(false);
    expect(changed).not.toHaveBeenCalled();
  });
});

/** The slab's edge: the thickness the shop sets, and what is sent with it. */
describe("SellerConsole: the slab's edge", () => {
  /** The edge fields only show when the slab is offered for a countertop. */
  async function offerCountertop(user: ReturnType<typeof userEvent.setup>) {
    render(<SellerConsole onChange={() => {}} />);
    await screen.findByText("My tiles (1)");
    await user.click(screen.getByRole("button", { name: "countertop" }));
    return screen.getByLabelText("Thickness (mm)") as HTMLInputElement;
  }

  it("shows the edge only for a countertop, and starts at 20 mm and a square corner", async () => {
    const user = userEvent.setup();
    render(<SellerConsole onChange={() => {}} />);
    await screen.findByText("My tiles (1)");

    expect(screen.queryByLabelText("Thickness (mm)")).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "countertop" }));
    expect(screen.getByLabelText("Thickness (mm)")).toHaveValue(20);
    expect(screen.getByLabelText("Edge")).toHaveValue("square");
    // the schematic of the edge comes with it
    expect(screen.getByRole("img", { name: /Schematic of the slab's edge/ })).toBeInTheDocument();
  });

  it("previews the selected square or eased corner", async () => {
    const user = userEvent.setup();
    await offerCountertop(user);

    expect(screen.getByRole("img", { name: /square corner/ })).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText("Edge"), "eased");
    expect(screen.getByRole("img", { name: /eased corner/ })).toBeInTheDocument();
  });

  it("makes the thickness a millimetre thicker or thinner", async () => {
    const user = userEvent.setup();
    const input = await offerCountertop(user);

    await user.click(screen.getByRole("button", { name: "Increase thickness" }));
    expect(input.value).toBe("21");
    await user.click(screen.getByRole("button", { name: "Decrease thickness" }));
    expect(input.value).toBe("20");

    // the usual sizes are one click away
    const presets = screen.getByRole("group", { name: "Common thicknesses" });
    await user.click(within(presets).getByRole("button", { name: "40 mm" }));
    expect(input.value).toBe("40");
  });

  it("adjusts the overhang and keeps fractional product values", async () => {
    const user = userEvent.setup();
    const thickness = await offerCountertop(user);
    const overhang = screen.getByLabelText("Overhang (mm)") as HTMLInputElement;

    await user.click(screen.getByRole("button", { name: "Increase overhang" }));
    expect(overhang.value).toBe("21");

    await user.clear(thickness);
    await user.type(thickness, "20.5");
    await user.tab();
    expect(thickness.value).toBe("20.5");
    await user.clear(overhang);
    await user.type(overhang, "12.5");
    await user.tab();
    expect(overhang.value).toBe("12.5");

    const file = new File(["x"], "slab.jpg", { type: "image/jpeg" });
    await user.upload(screen.getByLabelText("Choose slab photo"), file);
    await user.click(screen.getByRole("button", { name: "Save to my tiles" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url === "/api/seller/tiles")).toBe(true));
    const save = calls.find((c) => c.method === "POST" && c.url === "/api/seller/tiles") as Call;
    const form = save.body as unknown as FormData;
    expect(form.get("thickness_mm")).toBe("20.5");
    expect(form.get("overhang_mm")).toBe("12.5");
  });

  it("clamps a thickness that is typed outside the range", async () => {
    const user = userEvent.setup();
    const input = await offerCountertop(user);

    await user.clear(input);
    await user.type(input, "500");
    await user.tab();
    expect(input.value).toBe("100");

    await user.clear(input);
    await user.type(input, "5");
    await user.tab();
    expect(input.value).toBe("12");
  });

  it("sends the thickness and the corner with a new tile", async () => {
    const user = userEvent.setup();
    await offerCountertop(user);

    await user.click(screen.getByRole("button", { name: "60 mm" }));
    const file = new File(["x"], "slab.jpg", { type: "image/jpeg" });
    await user.upload(screen.getByLabelText("Choose slab photo"), file);
    await user.click(screen.getByRole("button", { name: "Save to my tiles" }));

    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url === "/api/seller/tiles")).toBe(true));
    const save = calls.find((c) => c.method === "POST" && c.url === "/api/seller/tiles") as Call;
    const form = save.body as unknown as FormData;
    expect(form.get("thickness_mm")).toBe("60");
    expect(form.get("overhang_mm")).toBe("20");
    expect(form.get("edge_profile")).toBe("square");
  });

  it("keeps a product's own edge when it is changed", async () => {
    const user = userEvent.setup();
    render(<SellerConsole onChange={() => {}} />);
    await screen.findByText("Calacatta Gold");

    await user.click(screen.getByRole("button", { name: "Edit Calacatta Gold" }));
    const input = screen.getByLabelText("Thickness (mm)") as HTMLInputElement;
    expect(input.value).toBe("30");
    expect(screen.getByLabelText("Overhang (mm)")).toHaveValue(25);
    expect(screen.getByLabelText("Edge")).toHaveValue("half_bullnose");

    await user.click(screen.getByRole("button", { name: "Increase thickness" }));
    await user.click(screen.getByRole("button", { name: "Save changes" }));

    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    const put = calls.find((c) => c.method === "PUT") as Call;
    expect(put.url).toContain("/api/marbles/m2");
    // the product's own profile survives the edit (anything but "eased" became square)
    expect(JSON.parse(put.body)).toMatchObject({ thickness_mm: 31, overhang_mm: 25, edge_profile: "half_bullnose" });
  });
});
