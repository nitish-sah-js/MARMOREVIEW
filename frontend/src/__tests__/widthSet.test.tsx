/**
 * "Width of yellow area" in Fix a surface: a width the customer typed is their word
 * about the room's size, and the save says so (`width_set: true`) - the backend then
 * sets the whole room's scale with it. The field's own estimate (rounded to 10 cm)
 * sent back is not a measurement: taken as one, the floor got tiles of another size
 * than the walls, and a wall ignored the typed width altogether.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Room, Scan } from "../api";
import { Visualize } from "../pages/Visualize";

interface Call {
  url: string;
  method: string;
  body: string;
}
let calls: Call[] = [];
const reply = (data: unknown) =>
  ({ ok: true, status: 200, statusText: "OK", json: async () => data }) as unknown as Response;

const selection = {
  mask_id: "0123456789abcdef", overlay: "", segmenter: "classic",
  quad: [[10, 10], [90, 10], [90, 90], [10, 90]], quad_width_mm: 504, quad_height_mm: 646,
  geometry_source: "points", focal_px: 500,
};
const scan: Scan = { status: "ok", surfaces: [] };
const room: Room = { id: "aaaaaaaaaaaaaaaa", image_url: "/files/rooms/r.jpg", width: 100, height: 100, scan };

const ctx = new Proxy({}, { get: (_, k) => (k === "measureText" ? () => ({ width: 10 }) : () => undefined) });

class FakeImage {
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  width = 100;
  height = 100;
  naturalWidth = 100;
  naturalHeight = 100;
  constructor(public src = "") {
    setTimeout(() => this.onload?.(), 0);
  }
}

beforeEach(() => {
  calls = [];
  vi.stubGlobal("Image", FakeImage);
  HTMLCanvasElement.prototype.getContext = vi.fn(() => ctx) as never;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    calls.push({ url, method, body: (init?.body as string) ?? "" });
    if (url.endsWith("/selection")) return reply(selection);
    if (url.endsWith("/scan/surfaces") && method === "POST") return reply(scan);
    return reply([]);
  }));
});

afterEach(() => {
  vi.unstubAllGlobals();
});

async function open(kind: "wall" | "floor" | "countertop", replaces: string) {
  render(<Visualize marbles={[]} room={room} kind={kind} replaces={replaces} onDone={() => {}} />);
  const user = userEvent.setup();
  const use = await screen.findByRole("button", { name: "Use this surface" });
  await waitFor(() => expect(use).toBeEnabled());
  return { user, use, width: screen.getByLabelText(/Width of yellow area/) as HTMLInputElement };
}

async function saved() {
  await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/scan/surfaces"))).toBe(true));
  return JSON.parse(calls.find((c) => c.method === "POST" && c.url.endsWith("/scan/surfaces"))!.body);
}

describe("the width the customer typed", () => {
  it.each([["wall", "wall-1"], ["floor", "floor"], ["countertop", "counter-1"]] as const)(
    "is sent as a measurement on a %s",
    async (kind, replaces) => {
      const { user, use, width } = await open(kind, replaces);
      expect(width.value).toBe("0.5"); // the scan's 504 mm, to the cm
      fireEvent.change(width, { target: { value: "1.5" } }); // select all, type
      await user.click(use);
      const body = await saved();
      expect(body).toMatchObject({ kind, replaces, quad_width_mm: 1500, width_set: true });
    },
  );

  it("is not claimed when nothing was typed", async () => {
    const { user, use } = await open("wall", "wall-1");
    await user.click(use);
    expect(await saved()).not.toHaveProperty("width_set");
  });

  it("says that it sizes the whole room", async () => {
    const { width } = await open("wall", "wall-1");
    expect(screen.getByText(/Estimated from the photo.*whole room/)).toBeInTheDocument();
    fireEvent.change(width, { target: { value: "2" } });
    expect(screen.getByText(/Your size.*whole room/)).toBeInTheDocument();
  });
});
