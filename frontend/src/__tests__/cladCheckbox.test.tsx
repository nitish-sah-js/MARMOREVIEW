/**
 * "This is a box or pillar: tile every side" in Fix a surface: the save asks the
 * backend to split the selection into the object's faces (`clad: true`), only for a
 * wall, and the box being re-fixed starts with it ticked.
 */
import { render, screen, waitFor } from "@testing-library/react";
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
  quad: [[10, 10], [90, 10], [90, 90], [10, 90]], quad_width_mm: 800, quad_height_mm: 800,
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

async function save() {
  const user = userEvent.setup();
  const use = await screen.findByRole("button", { name: "Use this surface" });
  await waitFor(() => expect(use).toBeEnabled());
  return { user, use };
}

describe("tile every side of a box", () => {
  it("is asked for when ticked", async () => {
    render(<Visualize marbles={[]} room={room} kind="wall" replaces="wall-1" onDone={() => {}} />);
    const { user, use } = await save();
    const box = screen.getByRole("checkbox", { name: /tile every side/ });
    expect(box).not.toBeChecked();
    await user.click(box);
    await user.click(use);
    await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/scan/surfaces"))).toBe(true));
    const body = JSON.parse(calls.find((c) => c.url.endsWith("/scan/surfaces"))!.body);
    expect(body).toMatchObject({ kind: "wall", replaces: "wall-1", clad: true });
  });

  it("is not sent when unticked", async () => {
    render(<Visualize marbles={[]} room={room} kind="wall" replaces="wall-1" onDone={() => {}} />);
    const { user, use } = await save();
    await user.click(use);
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/scan/surfaces"))).toBe(true));
    expect(JSON.parse(calls.find((c) => c.url.endsWith("/scan/surfaces"))!.body)).not.toHaveProperty("clad");
  });

  it("starts ticked when the surface fixed is a box's face", async () => {
    render(<Visualize marbles={[]} room={room} kind="wall" replaces="wall-3" cladInitially onDone={() => {}} />);
    await save();
    expect(screen.getByRole("checkbox", { name: /tile every side/ })).toBeChecked();
  });

  it("is offered for walls only", async () => {
    render(<Visualize marbles={[]} room={room} kind="floor" replaces="floor" onDone={() => {}} />);
    await save();
    expect(screen.queryByRole("checkbox", { name: /tile every side/ })).toBeNull();
  });
});
