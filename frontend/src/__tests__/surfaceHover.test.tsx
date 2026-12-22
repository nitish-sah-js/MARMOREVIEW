/**
 * Hovering the photo, or a wall's button, says which wall is which. Nothing else happens:
 * the divider drags as before, and a finger highlights nothing.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Marble, Room, ScanSurface } from "../api";
import { AuthProvider } from "../auth";
import { RoomView } from "../pages/RoomView";

if (typeof window.PointerEvent === "undefined") {
  class PointerEventStandIn extends MouseEvent {
    readonly pointerId: number;
    readonly pointerType: string;
    constructor(type: string, init: PointerEventInit = {}) {
      super(type, init);
      this.pointerId = init.pointerId ?? 0;
      this.pointerType = init.pointerType ?? "";
    }
  }
  (window as unknown as { PointerEvent: typeof PointerEventStandIn }).PointerEvent = PointerEventStandIn;
}

const ROOM = "aaaaaaaaaaaaaaaa";
const W = 80;
const H = 60;
const AQUA = {
  id: "cccccccccccccccc", name: "Aqua", image_url: "/files/marbles/c.jpg", width_mm: 600, height_mm: 600, finish: "polished",
  surfaces: ["floor", "wall"], owner_id: "u1", thickness_mm: 20, overhang_mm: 20, edge_profile: "square",
} as unknown as Marble;
const surface = (id: string, kind: string, label: string) => ({
  id, kind, label, group: null, quad: [[0, 0], [10, 0], [10, 10], [0, 10]],
  width_mm: 1000, height_mm: 1000, offset_mm: [0, 0], splits: [], parts: {},
}) as unknown as ScanSurface;
const room = {
  id: ROOM, image_url: `/files/rooms/${ROOM}.jpg`, width: W, height: H,
  scan: { status: "ok", surfaces: [surface("floor", "floor", "Floor"), surface("wall-1", "wall", "Wall 1"), surface("wall-2", "wall", "Wall 2")] },
} as unknown as Room;

/** The room as it is drawn: Wall 1 the left half above, Wall 2 the right half above, the floor below. */
const inside: Record<string, (x: number, y: number) => boolean> = {
  "wall-1": (x, y) => y < 40 && x < 40,
  "wall-2": (x, y) => y < 40 && x >= 40,
  floor: (_, y) => y >= 40,
};
/** The server's map (`GET /api/rooms/{id}/surface-map`): a surface's place in the scan + 1, times 8. */
const ORDER = ["floor", "wall-1", "wall-2"];
const MAP_STEP = 8;
/** surfaces the server's map does not show (and whose own mask cannot be read) */
let missing: string[] = [];
/** a server that cannot draw the map: the scan's own masks are what is left */
let noMap = false;
let asked: string[] = [];

class FakeImage {
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  naturalWidth = W;
  naturalHeight = H;
  url = "";
  set src(url: string) {
    this.url = url;
    asked.push(url);
    const gone = url.includes("/surface-map") ? noMap : missing.some((id) => url.includes(`/${id}.png`));
    setTimeout(() => (gone ? this.onerror?.() : this.onload?.()), 0);
  }
  get src() {
    return this.url;
  }
}

const reply = (data: unknown, status = 200) =>
  ({ ok: status < 400, status, statusText: "OK", json: async () => data }) as unknown as Response;

beforeEach(() => {
  missing = [];
  noMap = false;
  asked = [];
  window.location.hash = "";
  vi.stubGlobal("Image", FakeImage);
  vi.stubGlobal("ImageData", class { constructor(public data: Uint8ClampedArray, public width: number, public height: number) {} });
  HTMLCanvasElement.prototype.getContext = vi.fn(() => {
    let drawn = "";
    return {
      clearRect: () => undefined,
      drawImage: (img: FakeImage) => (drawn = img.url),
      putImageData: () => undefined,
      getImageData: (_x: number, _y: number, w: number, h: number) => {
        const data = new Uint8ClampedArray(w * h * 4);
        const own = inside[/\/files\/scans\/[^/]+\/([^/]+)\.png/.exec(drawn)?.[1] ?? ""];
        if (own) for (let i = 0; i < w * h; i++) data.fill(own(i % w, Math.floor(i / w)) ? 255 : 0, i * 4, i * 4 + 4);
        if (!drawn.includes(`/api/rooms/${ROOM}/surface-map`)) return { data };
        for (let i = 0; i < w * h; i++) {
          const k = ORDER.findIndex((id) => !missing.includes(id) && inside[id](i % w, Math.floor(i / w)));
          data.fill((k + 1) * MAP_STEP, i * 4, i * 4 + 4);
        }
        return { data };
      },
    };
  }) as never;
  vi.stubGlobal("fetch", vi.fn(async (input: string) => {
    const url = String(input);
    if (url.startsWith("/api/auth/me")) return reply({ detail: "sign in first" }, 401);
    if (url.endsWith("/compose")) return reply({ image_url: "/files/renders/r.jpg" });
    return reply([]);
  }));
});
afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

async function open({ bare = false } = {}) {
  // (a link whose only tile lies on a surface the room does not have leaves every surface bare)
  const layers = [{ k: "wall", p: AQUA.id, t: bare ? "wall-9" : "all" }];
  render(
    <AuthProvider>
      <RoomView onBack={() => undefined} onChangeRoom={() => undefined} products={[AQUA]} initial={{ product: AQUA, kind: "wall" }}
        restore={{ room, layers: layers as never }} onFix={() => undefined} />
    </AuthProvider>,
  );
  await waitFor(() => expect(document.querySelector(".surface-hover.ready")).not.toBeNull());
  if (!bare) await waitFor(() => expect(document.querySelector(".compare")).not.toBeNull());
  const photo = document.querySelector(".surface-hover") as HTMLElement;
  for (const el of [photo, document.querySelector(".compare")]) {
    if (el) el.getBoundingClientRect = () => ({ left: 0, top: 0, right: W, bottom: H, width: W, height: H, x: 0, y: 0, toJSON: () => ({}) }) as DOMRect;
  }
  return photo;
}

const mouse = (x: number, y: number, buttons = 0) => ({ pointerId: 1, pointerType: "mouse", clientX: x, clientY: y, buttons, button: 0 });
/** What is named on the photo. */
const named = () => [...document.querySelectorAll(".surface-name")].map((e) => e.textContent);
const inner = () => document.querySelector(".compare") ?? document.querySelector(".stage-photo")!;

describe("hovering the photo", () => {
  it("names the wall under the mouse, and nothing once it leaves", async () => {
    const photo = await open();
    fireEvent.pointerMove(inner(), mouse(60, 10));
    expect(named()).toEqual(["Wall 2"]);
    fireEvent.pointerMove(inner(), mouse(10, 10));
    expect(named()).toEqual(["Wall 1"]);
    fireEvent.pointerMove(inner(), mouse(10, 50));
    expect(named()).toEqual(["Floor"]);
    fireEvent.pointerLeave(photo, mouse(90, 10));
    expect(named()).toEqual([]);
  });

  it("works before any tile is laid", async () => {
    await open({ bare: true });
    expect(document.querySelector(".compare")).toBeNull();
    fireEvent.pointerMove(inner(), mouse(60, 10));
    expect(named()).toEqual(["Wall 2"]);
  });

  it("does nothing for a finger", async () => {
    await open();
    fireEvent.pointerMove(inner(), { ...mouse(60, 10), pointerType: "touch" });
    expect(named()).toEqual([]);
  });

  it("gets out of the way while the divider is dragged, and the divider still moves", async () => {
    await open();
    fireEvent.pointerMove(inner(), mouse(60, 10));
    fireEvent.pointerDown(inner(), mouse(60, 10, 1));
    expect(named()).toEqual([]);
    fireEvent.pointerMove(inner(), mouse(20, 10, 1));
    expect(named()).toEqual([]);
    expect(screen.getByRole("slider", { name: "Compare before and after" })).toHaveValue("25");
    fireEvent.pointerUp(inner(), mouse(20, 10));
    fireEvent.pointerMove(inner(), mouse(21, 10));
    expect(named()).toEqual(["Wall 1"]);
  });

  it("reads the room as the server draws it, in one request", async () => {
    await open();
    expect(asked.filter((u) => u.includes("/surface-map"))).toHaveLength(1);
    expect(asked.some((u) => u.includes("/files/scans/"))).toBe(false);
  });

  it("falls back on the scan's own masks when the server cannot draw the room", async () => {
    noMap = true;
    await open();
    expect(asked.filter((u) => u.includes("/files/scans/"))).toHaveLength(3);
    fireEvent.pointerMove(inner(), mouse(60, 10));
    expect(named()).toEqual(["Wall 2"]);
    fireEvent.pointerMove(inner(), mouse(10, 50));
    expect(named()).toEqual(["Floor"]);
  });

  it("goes on without a surface the map does not show", async () => {
    missing = ["wall-2"];
    await open();
    fireEvent.pointerMove(inner(), mouse(60, 10));
    expect(named()).toEqual([]);
    fireEvent.pointerMove(inner(), mouse(10, 10));
    expect(named()).toEqual(["Wall 1"]);
    expect(screen.queryByRole("alert")).toBeNull();
  });
});

describe("hovering a wall's button", () => {
  const button = (name: string) => screen.getByRole("radio", { name });

  it("names that wall on the photo, and every wall for All walls", async () => {
    await open();
    fireEvent.pointerEnter(button("Wall 2"), mouse(0, 0));
    expect(named()).toEqual(["Wall 2"]);
    fireEvent.pointerLeave(button("Wall 2"), mouse(0, 0));
    expect(named()).toEqual([]);
    fireEvent.pointerEnter(button("All walls"), mouse(0, 0));
    expect(named()).toEqual(["Wall 1", "Wall 2"]);
  });

  it("does nothing for a finger's tap", async () => {
    await open();
    fireEvent.pointerEnter(button("Wall 2"), { ...mouse(0, 0), pointerType: "touch" });
    expect(named()).toEqual([]);
  });

  it("forgets the wall when its button goes away", async () => {
    await open();
    fireEvent.pointerEnter(button("Wall 2"), mouse(0, 0));
    fireEvent.click(screen.getByRole("button", { name: "Floor" })); // another section: no wall buttons
    expect(screen.queryByRole("radio")).toBeNull();
    expect(named()).toEqual([]);
  });
});
