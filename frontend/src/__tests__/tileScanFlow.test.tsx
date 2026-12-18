/**
 * The seller's form with the tile scanner: a photo with a background is cut to its tile,
 * and the corners travel with the upload; a photo without one is uploaded as before.
 *
 * The requests are mocked, and the photo shrinker (jsdom has no canvas to shrink with).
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

const FOUND = { corners: [[0.2, 0.2], [0.8, 0.2], [0.8, 0.8], [0.2, 0.8]], found: true, aspect: 2, blur_px: 2, sharp: true };

const product = {
  id: "m1", name: "slab", width_mm: 1200, height_mm: 600, finish: "polished", surfaces: ["floor"],
  image_url: "/files/marbles/m1.jpg",
};

interface Call {
  url: string;
  method: string;
  body: unknown;
}

let calls: Call[] = [];
let find: unknown = FOUND;
const photo = new File(["x"], "slab.jpg", { type: "image/jpeg" });

const reply = (data: unknown) =>
  ({ ok: true, status: 200, statusText: "OK", json: async () => data, blob: async () => new Blob(["p"]) }) as unknown as Response;

/** The last POST to exactly this address. */
const posted = (url: string) => [...calls].reverse().find((c) => c.method === "POST" && c.url === url);
const detectCalls = () => calls.filter((c) => c.url === "/api/seller/tile-scan/detect").length;
const formOf = (url: string) => posted(url)!.body as FormData;

beforeEach(() => {
  calls = [];
  find = FOUND;
  URL.createObjectURL = vi.fn(() => "blob:preview");
  URL.revokeObjectURL = vi.fn();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const method = init?.method ?? "GET";
      calls.push({ url, method, body: init?.body });
      if (method === "GET") return reply([]);
      if (url === "/api/seller/tile-scan/detect") {
        if (find === "fail")
          return {
            ok: false, status: 500, statusText: "Internal Server Error",
            json: async () => ({ detail: "Something went wrong on the server." }),
          } as unknown as Response;
        return reply(find);
      }
      if (url === "/api/seller/tile-scan/preview") return reply({});
      return reply(product);
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("SellerConsole: the tile scan", () => {
  it("a photo with a background is cut to its tile, and the corners go with the upload", async () => {
    render(<SellerConsole onChange={() => {}} />);
    await openForm();
    await userEvent.upload(screen.getByLabelText("Choose slab photo"), photo);
    await userEvent.click(await screen.findByRole("button", { name: "Use this tile" }));
    await userEvent.click(await screen.findByRole("button", { name: "Add to catalog" }));
    await waitFor(() => expect(posted("/api/marbles")).toBeDefined());
    const form = formOf("/api/marbles");
    expect(JSON.parse(form.get("corners") as string)).toEqual(FOUND.corners);
    expect((form.get("image") as File).name).toBe("slab.jpg"); // the original, not the small copy
  });

  it("a photo with no background is uploaded as before", async () => {
    find = { ...FOUND, corners: [[0, 0], [1, 0], [1, 1], [0, 1]], found: false };
    render(<SellerConsole onChange={() => {}} />);
    await openForm();
    await userEvent.upload(screen.getByLabelText("Choose slab photo"), photo);
    await waitFor(() => expect(posted("/api/seller/tile-scan/detect")).toBeDefined());
    expect(screen.queryByRole("dialog", { name: "Scan a tile" })).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "Add to catalog" }));
    await waitFor(() => expect(posted("/api/marbles")).toBeDefined());
    expect(formOf("/api/marbles").has("corners")).toBe(false);
  });

  it("a failed detection leaves the plain upload working", async () => {
    find = "fail";
    render(<SellerConsole onChange={() => {}} />);
    await openForm();
    await userEvent.upload(screen.getByLabelText("Choose slab photo"), photo);
    await waitFor(() => expect(posted("/api/seller/tile-scan/detect")).toBeDefined());
    await userEvent.click(screen.getByRole("button", { name: "Add to catalog" }));
    await waitFor(() => expect(posted("/api/marbles")).toBeDefined());
    expect(formOf("/api/marbles").has("corners")).toBe(false);
    expect(screen.queryByText("Something went wrong on the server.")).toBeNull(); // not the seller's problem
  });

  it("'Use the photo as it is' sends no corners", async () => {
    render(<SellerConsole onChange={() => {}} />);
    await openForm();
    await userEvent.upload(screen.getByLabelText("Choose slab photo"), photo);
    await userEvent.click(await screen.findByRole("button", { name: "Use the photo as it is" }));
    await userEvent.click(screen.getByRole("button", { name: "Add to catalog" }));
    await waitFor(() => expect(posted("/api/marbles")).toBeDefined());
    expect(formOf("/api/marbles").has("corners")).toBe(false);
  });

  it("says when the size typed is not the photo's shape", async () => {
    render(<SellerConsole onChange={() => {}} />); // the photo looks 2 : 1; the form's default is 1200 x 600
    await openForm();
    await userEvent.upload(screen.getByLabelText("Choose slab photo"), photo);
    await userEvent.click(await screen.findByRole("button", { name: "Use this tile" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Scan a tile" })).toBeNull());
    expect(screen.queryByText(/Check the width and the height/)).toBeNull();
    const height = screen.getByLabelText("Height (mm)");
    await userEvent.clear(height);
    await userEvent.type(height, "1200");
    expect(
      screen.getByText("The photo looks about 2 : 1, but the size typed is 1 : 1. Check the width and the height."),
    ).toBeInTheDocument();
  });

  it("picking another photo forgets the last one's corners", async () => {
    render(<SellerConsole onChange={() => {}} />);
    await openForm();
    await userEvent.upload(screen.getByLabelText("Choose slab photo"), photo);
    await userEvent.click(await screen.findByRole("button", { name: "Use this tile" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Scan a tile" })).toBeNull());
    find = { ...FOUND, found: false };
    await userEvent.upload(screen.getByLabelText("Choose slab photo"), new File(["y"], "other.jpg", { type: "image/jpeg" }));
    await waitFor(() => expect(detectCalls()).toBe(2));
    await userEvent.click(screen.getByRole("button", { name: "Add to catalog" }));
    await waitFor(() => expect(posted("/api/marbles")).toBeDefined());
    expect(formOf("/api/marbles").has("corners")).toBe(false);
  });

  it("opens the camera from the form", async () => {
    render(<SellerConsole onChange={() => {}} />);
    await openForm();
    await userEvent.click(screen.getByRole("button", { name: "Scan with the camera" }));
    expect(screen.getByRole("dialog", { name: "Scan a tile" })).toBeInTheDocument();
  });
});

describe("SellerConsole: a late answer", () => {
  it("does not reopen the scanner after the tile was already saved", async () => {
    let answer: () => void = () => {};
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        const method = init?.method ?? "GET";
        calls.push({ url, method, body: init?.body });
        if (method === "GET") return reply([]);
        if (url === "/api/seller/tile-scan/detect") return new Promise<Response>((r) => (answer = () => r(reply(FOUND))));
        return reply(product);
      }),
    );
    render(<SellerConsole onChange={() => {}} />);
    await openForm();
    await userEvent.upload(screen.getByLabelText("Choose slab photo"), photo);
    await userEvent.click(screen.getByRole("button", { name: "Add to catalog" }));
    await waitFor(() => expect(posted("/api/marbles")).toBeDefined());
    answer();
    await new Promise((r) => setTimeout(r, 50));
    expect(screen.queryByRole("dialog", { name: "Scan a tile" })).toBeNull();
  });
});
