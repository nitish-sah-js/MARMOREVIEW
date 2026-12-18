/**
 * The seller's page on a phone: the form's size fields hold what is typed, every save says what
 * it did right under its button (the lists are far below), a card's Edit brings the form into
 * view, the account is folded away, and a tile found in a picked photo does not throw a
 * full-screen editor over a field being typed in.
 *
 * The requests are the only thing mocked, and the photo shrinker (jsdom has no canvas).
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SellerConsole } from "../pages/SellerConsole";

/** The plus button opens the form for a tile in a drawer. */
async function openForm() {
  await userEvent.click(await screen.findByRole("button", { name: "Add a tile" }));
}

vi.mock("../lib/image", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../lib/image")>()),
  downscaleImage: vi.fn(async (f: Blob) => f),
}));

const product = {
  id: "m1", name: "Nero Marquina", width_mm: 600, height_mm: 600, finish: "polished", surfaces: ["floor", "wall"],
  image_url: "/files/marbles/m1.jpg",
};
/** What a new tile becomes: a product of the catalogue. */
const added = {
  id: "m2", name: "slab", width_mm: 1200, height_mm: 600, finish: "polished", surfaces: ["floor"],
  image_url: "/files/marbles/m2.jpg",
};
const FOUND = { corners: [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]], found: true, aspect: 2, blur_px: 2, sharp: true };

interface Call {
  url: string;
  method: string;
  body: unknown;
}

let calls: Call[] = [];
/** The tile detection answers when the test says so (null: at once, "not found"). */
let answerDetect: (() => void) | null = null;
let holdDetect = false;
const scrolled: Element[] = [];

const reply = (data: unknown) =>
  ({ ok: true, status: 200, statusText: "OK", json: async () => data, blob: async () => new Blob(["p"]) }) as unknown as Response;

beforeEach(() => {
  calls = [];
  holdDetect = false;
  answerDetect = null;
  scrolled.length = 0;
  URL.createObjectURL = vi.fn(() => "blob:preview");
  URL.revokeObjectURL = vi.fn();
  // jsdom does not scroll: the elements asked to come into view are noted
  Element.prototype.scrollIntoView = vi.fn(function (this: Element) {
    scrolled.push(this);
  });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      calls.push({ url, method, body: init?.body });
      if (url === "/api/marbles" && method === "GET") {
        return reply(calls.some((c) => c.method === "POST" && c.url === "/api/marbles") ? [added, product] : [product]);
      }
      if (url === "/api/marbles" && method === "POST") return reply(added);
      if (url === "/api/seller/tile-scan/detect") {
        if (holdDetect) return new Promise<Response>((r) => (answerDetect = () => r(reply(FOUND))));
        return reply({ ...FOUND, found: false });
      }
      if (url.startsWith("/api/marbles/") && method === "PUT") return reply(product);
      return reply({ ok: true });
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
  Reflect.deleteProperty(Element.prototype, "scrollIntoView");
});

const photo = new File(["x"], "slab.jpg", { type: "image/jpeg" });

describe("the seller's form on a phone", () => {
  it("is about tiles", async () => {
    render(<SellerConsole onChange={() => {}} />);
    await screen.findByText("Nero Marquina");
    expect(screen.queryByRole("heading", { name: "Add a tile" })).toBeNull(); // the form is in a drawer, from the plus button
    await openForm();
    expect(await screen.findByRole("heading", { name: "Add a tile" })).toBeInTheDocument();
  });

  it("keeps a size field empty while it is retyped (no 0, no 0600)", async () => {
    const user = userEvent.setup();
    render(<SellerConsole onChange={() => {}} />);
    await openForm();
    await screen.findByText("Nero Marquina");
    const width = screen.getByLabelText("Width (mm)") as HTMLInputElement;
    expect(width).toHaveAttribute("inputmode", "numeric");

    await user.clear(width);
    expect(width.value).toBe("");
    // nothing to save with no width, and the form says why
    await user.upload(screen.getByLabelText("Choose slab photo"), photo);
    expect(screen.getByRole("button", { name: "Add to catalog" })).toBeDisabled();
    expect(screen.getByText("Type the width and the height in millimetres, from 50 to 5000.")).toBeInTheDocument();

    await user.type(width, "600");
    expect(width.value).toBe("600");
    await user.click(screen.getByRole("button", { name: "Add to catalog" }));
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url === "/api/marbles")).toBe(true));
    const form = calls.find((c) => c.method === "POST" && c.url === "/api/marbles")!.body as FormData;
    expect(form.get("width_mm")).toBe("600");
  });

  it("offers the decimal keypad for the slab's thickness and overhang", async () => {
    const user = userEvent.setup();
    render(<SellerConsole onChange={() => {}} />);
    await openForm();
    await screen.findByText("Nero Marquina");
    await user.click(screen.getByRole("button", { name: "countertop" }));
    expect(screen.getByLabelText("Thickness (mm)")).toHaveAttribute("inputmode", "decimal");
    expect(screen.getByLabelText("Overhang (mm)")).toHaveAttribute("inputmode", "decimal");
  });

  it("says what a save did right under its button, and shows the new tile on request", async () => {
    const user = userEvent.setup();
    render(<SellerConsole onChange={() => {}} />);
    await openForm();
    await screen.findByText("Nero Marquina");
    await user.upload(screen.getByLabelText("Choose slab photo"), photo);
    await user.click(screen.getByRole("button", { name: "Add to catalog" }));

    expect(await screen.findByText('Added "slab" to the catalog.')).toBeInTheDocument();
    await screen.findByText("Catalog (2)");
    await user.click(screen.getByRole("button", { name: "Show it" }));
    await waitFor(() => expect(scrolled.some((el) => el.id === "catalog-card-m2")).toBe(true));
    expect(document.activeElement?.id).toBe("catalog-card-m2");
  });

  it("opens the form in its drawer when a card's Edit is tapped", async () => {
    const user = userEvent.setup();
    render(<SellerConsole onChange={() => {}} />);
    await screen.findByText("Nero Marquina");
    await user.click(screen.getByRole("button", { name: "Edit Nero Marquina" }));
    expect(screen.getByRole("heading", { name: "Edit the product" })).toBeInTheDocument();
    expect(screen.getByRole("dialog", { name: "Edit the product" })).toBeInTheDocument();
    expect(screen.getByDisplayValue("Nero Marquina")).toBeInTheDocument();
  });

  it("loads the cards' photos lazily", async () => {
    render(<SellerConsole onChange={() => {}} />);
    const img = await screen.findByRole("img", { name: "Nero Marquina" });
    expect(img).toHaveAttribute("loading", "lazy");
    expect(img).toHaveAttribute("decoding", "async");
  });
});

describe("a tile found in a picked photo", () => {
  it("says it is looking, and asks first when the seller is typing", async () => {
    holdDetect = true;
    const user = userEvent.setup();
    render(<SellerConsole onChange={() => {}} />);
    await openForm();
    await screen.findByText("Nero Marquina");
    await user.upload(screen.getByLabelText("Choose slab photo"), photo);
    expect(await screen.findByText("Looking for the tile in the photo…")).toBeInTheDocument();

    // the seller types the name meanwhile
    const name = screen.getByLabelText("Name");
    await user.click(name);
    await user.type(name, "Statu");
    await waitFor(() => expect(answerDetect).not.toBeNull());
    answerDetect!();

    expect(await screen.findByText("We found the tile in the photo.")).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Scan a tile" })).toBeNull();
    expect(screen.queryByText("Looking for the tile in the photo…")).toBeNull();
    expect(name).toHaveFocus();

    await user.click(screen.getByRole("button", { name: "Check its corners" }));
    expect(screen.getByRole("dialog", { name: "Scan a tile" })).toBeInTheDocument();
  });

  it("keeps the whole photo when the seller says so", async () => {
    holdDetect = true;
    const user = userEvent.setup();
    render(<SellerConsole onChange={() => {}} />);
    await openForm();
    await screen.findByText("Nero Marquina");
    await user.upload(screen.getByLabelText("Choose slab photo"), photo);
    await user.click(screen.getByLabelText("Name"));
    await waitFor(() => expect(answerDetect).not.toBeNull());
    answerDetect!();
    await user.click(await screen.findByRole("button", { name: "Keep the whole photo" }));
    expect(screen.queryByText("We found the tile in the photo.")).toBeNull();
    expect(screen.queryByRole("dialog", { name: "Scan a tile" })).toBeNull();
  });

  it("opens the corners at once when nobody is typing", async () => {
    holdDetect = true;
    const user = userEvent.setup();
    render(<SellerConsole onChange={() => {}} />);
    await openForm();
    await screen.findByText("Nero Marquina");
    await user.upload(screen.getByLabelText("Choose slab photo"), photo);
    await waitFor(() => expect(answerDetect).not.toBeNull());
    answerDetect!();
    expect(await screen.findByRole("dialog", { name: "Scan a tile" })).toBeInTheDocument();
  });
});
