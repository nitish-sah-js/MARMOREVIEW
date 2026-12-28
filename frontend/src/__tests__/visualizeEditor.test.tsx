/**
 * Fix a surface on a phone: the "Width of yellow area" field can be cleared and retyped
 * (0.8, 1,5) instead of snapping back; a stroke drawn while an edit is being made is not
 * silently lost (the canvas says it is busy and takes none); the Click tool has an
 * Include / Exclude switch a finger can use; the tool row holds every tool.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Room, Scan } from "../api";
import { Visualize } from "../pages/Visualize";

if (typeof window.PointerEvent === "undefined") {
  class PointerEventStandIn extends MouseEvent {
    readonly pointerId: number;
    readonly pointerType: string;
    constructor(type: string, init: PointerEventInit = {}) {
      super(type, init);
      this.pointerId = init.pointerId ?? 0;
      this.pointerType = init.pointerType ?? "mouse";
    }
  }
  (window as unknown as { PointerEvent: typeof PointerEventStandIn }).PointerEvent = PointerEventStandIn;
}

interface Call {
  url: string;
  method: string;
  body: string;
}
let calls: Call[] = [];
let holdLoop: (() => void) | null = null; // set: the loop request waits until it is called
const reply = (data: unknown) =>
  ({ ok: true, status: 200, statusText: "OK", json: async () => data }) as unknown as Response;

const selection = {
  mask_id: "0123456789abcdef", overlay: "", segmenter: "classic",
  quad: [[100, 100], [900, 100], [900, 700], [100, 700]], quad_width_mm: 504, quad_height_mm: 646,
  geometry_source: "points", focal_px: 500,
};
const scan: Scan = { status: "ok", surfaces: [] };
const room: Room = { id: "aaaaaaaaaaaaaaaa", image_url: "/files/rooms/r.jpg", width: 1000, height: 800, scan };

const ctx = new Proxy({}, { get: (_, k) => (k === "measureText" ? () => ({ width: 10 }) : () => undefined) });

class FakeImage {
  onload: (() => void) | null = null;
  constructor(public src = "") {
    setTimeout(() => this.onload?.(), 0);
  }
}

beforeEach(() => {
  calls = [];
  holdLoop = null;
  vi.stubGlobal("Image", FakeImage);
  HTMLCanvasElement.prototype.getContext = vi.fn(() => ctx) as never;
  vi.stubGlobal("fetch", vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    calls.push({ url, method, body: (init?.body as string) ?? "" });
    if (url.endsWith("/selection")) return reply(selection);
    if (url.endsWith("/segment/loop")) {
      const answer = reply({ ...selection, mask_id: "fedcba9876543210" });
      if (!holdLoop) return answer;
      return new Promise<Response>((resolve) => {
        const release = holdLoop!;
        holdLoop = () => {
          release();
          resolve(answer);
        };
      });
    }
    if (url.endsWith("/scan/surfaces") && method === "POST") return reply(scan);
    return reply([]);
  }));
});

afterEach(() => {
  vi.unstubAllGlobals();
});

async function open() {
  render(<Visualize marbles={[]} room={room} kind="wall" replaces="wall-1" onDone={() => {}} />);
  const use = await screen.findByRole("button", { name: "Use this surface" });
  await waitFor(() => expect(use).toBeEnabled());
  return { use, width: screen.getByLabelText(/Width of yellow area/) as HTMLInputElement };
}

const posts = () => calls.filter((c) => c.method === "POST" && c.url.endsWith("/scan/surfaces"));

describe("the width field", () => {
  it("can be cleared, and a cleared field shows the width in use again when left", async () => {
    const { width } = await open();
    expect(width.value).toBe("0.5");
    expect(width).toHaveAttribute("inputmode", "decimal");
    fireEvent.focus(width);
    fireEvent.change(width, { target: { value: "" } });
    expect(width.value).toBe(""); // it used to snap back to 0.5 at once
    fireEvent.blur(width);
    expect(width.value).toBe("0.5");
  });

  it("takes 0.8 typed key by key, and saves it as the customer's width", async () => {
    const { use, width } = await open();
    const user = userEvent.setup();
    await user.clear(width);
    await user.type(width, "0.8");
    expect(width.value).toBe("0.8");
    await user.click(use);
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(JSON.parse(posts()[0].body)).toMatchObject({ quad_width_mm: 800, width_set: true });
  });

  it("takes a decimal comma, and Enter settles the field", async () => {
    const { use, width } = await open();
    const user = userEvent.setup();
    await user.clear(width);
    await user.type(width, "1,5{Enter}");
    expect(width.value).toBe("1.5");
    await user.click(use);
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(JSON.parse(posts()[0].body)).toMatchObject({ quad_width_mm: 1500, width_set: true });
  });

  it("keeps the last width when an unfinished entry is left", async () => {
    const { use, width } = await open();
    const user = userEvent.setup();
    await user.clear(width);
    await user.type(width, "2");
    await user.clear(width);
    await user.type(width, ".");
    await user.tab();
    expect(width.value).toBe("2");
    await user.click(use);
    await waitFor(() => expect(posts()).toHaveLength(1));
    expect(JSON.parse(posts()[0].body)).toMatchObject({ quad_width_mm: 2000, width_set: true });
  });
});

/** A finger's loop around a 200 px square at (300, 300). */
function drawLoop(canvas: Element, id: number) {
  const at = (x: number, y: number) => ({ pointerId: id, pointerType: "touch", clientX: x, clientY: y, button: 0 });
  fireEvent.pointerDown(canvas, at(300, 300));
  for (let i = 1; i <= 10; i++) fireEvent.pointerMove(canvas, at(300 + 20 * i, 300));
  for (let i = 1; i <= 10; i++) fireEvent.pointerMove(canvas, at(500, 300 + 20 * i));
  for (let i = 1; i <= 10; i++) fireEvent.pointerMove(canvas, at(500 - 20 * i, 500));
  fireEvent.pointerUp(canvas, at(300, 480));
}

describe("a stroke while an edit is being made", () => {
  it("is refused visibly: the canvas says what it is doing and sends nothing more", async () => {
    await open();
    await userEvent.click(screen.getByRole("button", { name: "Circle" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Snap to edges" }));
    const canvas = document.querySelector("canvas.editor-canvas:not(.editor-live)")!;
    let released = false;
    holdLoop = () => {
      released = true;
    };
    drawLoop(canvas, 1);
    await waitFor(() => expect(calls.filter((c) => c.url.endsWith("/segment/loop"))).toHaveLength(1));
    expect(await screen.findByRole("status")).toHaveTextContent("Fitting to the edges…");
    expect(canvas).toHaveClass("locked");

    drawLoop(canvas, 2); // drawn during "Fitting to the edges…"
    expect(calls.filter((c) => c.url.endsWith("/segment/loop"))).toHaveLength(1);

    holdLoop!();
    expect(released).toBe(true);
    await waitFor(() => expect(canvas).not.toHaveClass("locked"));
    expect(screen.queryByRole("status")).toBeNull();
    drawLoop(canvas, 3); // and afterwards a stroke goes through again
    await waitFor(() => expect(calls.filter((c) => c.url.endsWith("/segment/loop"))).toHaveLength(2));
  });
});

describe("the tools", () => {
  it("start with Points, used exactly as drawn: Snap to edges is off", async () => {
    await open();
    expect(screen.getByRole("button", { name: "Points" })).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Circle" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByRole("checkbox", { name: "Snap to edges" })).not.toBeChecked();
    expect(screen.queryByText(/snapped to its edges/)).toBeNull();

    const canvas = document.querySelector("canvas.editor-canvas:not(.editor-live)")!;
    [[300, 300], [500, 300], [500, 500]].forEach(([clientX, clientY], i) => {
      const at = { pointerId: i + 1, pointerType: "mouse", clientX, clientY, button: 0 };
      fireEvent.pointerDown(canvas, at);
      fireEvent.pointerUp(canvas, at);
    });
    await userEvent.click(await screen.findByRole("button", { name: "Finish shape" }));
    const loops = () => calls.filter((c) => c.url.endsWith("/segment/loop"));
    await waitFor(() => expect(loops()).toHaveLength(1));
    expect(JSON.parse(loops()[0].body)).toMatchObject({ snap: false });
  });

  it("are one row of six, Corners among them", async () => {
    await open();
    const group = screen.getByRole("group", { name: "Selection tool" });
    const names = [...group.querySelectorAll("button")].map((b) => b.textContent);
    expect(names).toEqual(["Add", "Cut", "Edge", "Redraw", "Click", "Corners"]);
  });

  it("give the Click tool an Include / Exclude switch a finger can use", async () => {
    await open();
    const user = userEvent.setup();
    await user.click(screen.getByRole("button", { name: "Click" }));
    const exclude = screen.getByRole("button", { name: "Exclude" });
    expect(exclude).toHaveAttribute("aria-pressed", "false");
    await user.click(exclude);
    expect(exclude).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: "Include" })).toHaveAttribute("aria-pressed", "false");
    expect(screen.getByText(/switch to Exclude and tap it/)).toBeInTheDocument();
  });
});
