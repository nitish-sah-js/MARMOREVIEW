/**
 * The skirting's switch in the room view (B2S tests 18 and 20).
 *
 * The setting is on for every new room, goes with every compose, and is kept in the
 * room's link. The checkbox is shown only after a compose has answered "on" or "off":
 * the answer is the server saying the switch can do something in this room, and it
 * belongs to the request that is current (a late answer to an older one is ignored,
 * a failed compose forgets it).
 *
 * The requests are the only thing mocked (the image the compose names "loads").
 */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { AuthProvider } from "../auth";
import { downscaleImage } from "../lib/image";

// jsdom has no canvas to shrink a photo with
vi.mock("../lib/image", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../lib/image")>()),
  downscaleImage: vi.fn(async (f: Blob) => f),
}));

const ROOM_A = "aaaaaaaaaaaaaaaa";
const ROOM_B = "bbbbbbbbbbbbbbbb";
/** A room with a floor, a wall and a countertop. */
const ROOM_FULL = "dddddddddddddddd";

const seller = {
  id: "u1", email: "seller@example.com", role: "seller" as const, display_name: "S", shop_name: "",
  is_active: true, created_at: "2026-01-01T00:00:00+00:00", last_login_at: null,
};

const tile = {
  id: "cccccccccccccccc", name: "Aqua", image_url: "/files/marbles/c.jpg", width_mm: 600, height_mm: 600,
  finish: "polished", surfaces: ["floor", "wall", "countertop"], source: "seller", owner_id: "u1", thickness_mm: 20, overhang_mm: 20,
  edge_profile: "square",
};

const surface = (id: string, kind: string, label: string) => ({
  id, kind, label, group: null, quad: [[0, 0], [10, 0], [10, 10], [0, 10]],
  width_mm: 1000, height_mm: 1000, offset_mm: [0, 0], splits: [], parts: {},
});
const room = (id: string) => ({
  id, image_url: `/files/rooms/${id}.jpg`, width: 800, height: 600,
  scan: {
    status: "ok",
    surfaces: id === ROOM_FULL
      ? [surface("floor-1", "floor", "Floor"), surface("wall-1", "wall", "Wall 1"), surface("counter-1", "countertop", "Countertop 1")]
      : [surface("wall-1", "wall", "Wall 1")],
  },
});

interface Compose { roomId: string; body: Record<string, unknown> }
/** What the server answers to the n-th compose (0-based, over the whole test), if it is not the plain "on". */
type Answer = (n: number, c: Compose) => Promise<Response> | Response | undefined;

let composes: Compose[] = [];
let answer: Answer = () => undefined;

const reply = (data: unknown, status = 200) =>
  ({ ok: status < 400, status, statusText: "OK", json: async () => data }) as unknown as Response;
const answering = (skirting?: string) => reply({ image_url: "/files/renders/r.jpg", ...(skirting ? { skirting } : {}) });

class LoadingImage {
  onload: (() => void) | null = null;
  onerror: (() => void) | null = null;
  constructor() {
    // the compose's picture loads
  }
  set src(_: string) {
    setTimeout(() => this.onload?.(), 0);
  }
}

beforeEach(() => {
  composes = [];
  answer = () => undefined;
  window.location.hash = "";
  URL.createObjectURL = vi.fn(() => "blob:preview");
  URL.revokeObjectURL = vi.fn();
  vi.stubGlobal("Image", LoadingImage);
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    if (url.startsWith("/api/auth/me")) return reply(seller);
    if (url === "/api/marbles") return reply([tile]);
    if (url === "/api/rooms" && method === "POST") return reply(room(ROOM_B)); // an upload
    const m = url.match(/^\/api\/rooms\/([0-9a-f]{16})$/);
    if (m) return reply(room(m[1]));
    const c = url.match(/^\/api\/rooms\/([0-9a-f]{16})\/compose$/);
    if (c && method === "POST") {
      const call = { roomId: c[1], body: JSON.parse(String(init?.body)) as Record<string, unknown> };
      const n = composes.push(call) - 1;
      return (await answer(n, call)) ?? answering("on");
    }
    return reply([]);
  }));
});

afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

async function openRoom(hash: string) {
  window.location.hash = hash;
  render(<AuthProvider><App /></AuthProvider>);
}

async function go(hash: string) {
  window.location.hash = hash;
  window.dispatchEvent(new HashChangeEvent("hashchange"));
}

async function openAdjust() {
  const summary = await screen.findByText("Adjust wall tiles");
  if (!summary.closest("details")?.open) await userEvent.click(summary);
}

/** The compose number `n` (1-based) has been asked, answered and drawn: nothing is "Updating…" any more. */
async function settledAfter(n: number) {
  await waitFor(() => expect(composes.length).toBeGreaterThanOrEqual(n));
  await waitFor(() => {
    expect(screen.queryByText("Updating…")).toBeNull();
    expect(screen.queryByText("Laying your tiles…")).toBeNull();
  });
}

const photo = () => new File(["x"], "room.jpg", { type: "image/jpeg" });
const fileInput = (text: string) =>
  screen.getByText(text).querySelector<HTMLInputElement>("input[type=file]")!;

const box = () => screen.queryByRole("checkbox", { name: "Skirting" });
const sent = (n: number) => composes[n]?.body.skirting;

describe("the skirting's switch in the room view", () => {
  it("sends skirting true with the first compose, then false after the box is cleared, and keeps it in the link", async () => {
    await openRoom(`#room=${ROOM_A}&kind=wall`);
    await waitFor(() => expect(composes.length).toBe(1));
    expect(sent(0)).toBe(true);
    // today's link: nothing about the skirting while it is on
    await waitFor(() => expect(window.location.hash.startsWith(`#room=${ROOM_A}&kind=wall&layers=`)).toBe(true));
    expect(window.location.hash).not.toContain("skirting");

    await openAdjust();
    const checkbox = await screen.findByRole("checkbox", { name: "Skirting" });
    expect(checkbox).toBeChecked();
    await userEvent.click(checkbox);

    await waitFor(() => expect(composes.length).toBe(2));
    expect(sent(1)).toBe(false);
    await waitFor(() => expect(window.location.hash).toContain("&skirting=off&layers="));
    expect(screen.getByRole("checkbox", { name: "Skirting" })).not.toBeChecked();

    // and back on: the link is today's again
    await userEvent.click(screen.getByRole("checkbox", { name: "Skirting" }));
    await waitFor(() => expect(composes.length).toBe(3));
    expect(sent(2)).toBe(true);
    await waitFor(() => expect(window.location.hash).not.toContain("skirting"));
  });

  it("shows the box after an answer of off as well, and not after none or when the key is missing", async () => {
    answer = (n) => (n === 0 ? answering("off") : n === 1 ? answering("none") : answering() /* no key */);
    await openRoom(`#room=${ROOM_A}&kind=wall`);
    await waitFor(() => expect(composes.length).toBe(1));
    await openAdjust();
    // answered "off": shown (the server drew it off, whatever the box held)
    await screen.findByRole("checkbox", { name: "Skirting" });

    // a change that makes the next compose: "none" hides it
    await userEvent.selectOptions(screen.getByLabelText("Pattern"), "staggered");
    await waitFor(() => expect(composes.length).toBe(2));
    await waitFor(() => expect(box()).toBeNull());

    // and an answer with no such key at all is the same as "none"
    answer = () => answering();
    await userEvent.selectOptions(screen.getByLabelText("Pattern"), "continuous");
    await settledAfter(3);
    expect(composes.length).toBe(3);
    expect(box()).toBeNull();
  });

  it("hides the box again when a compose fails", async () => {
    await openRoom(`#room=${ROOM_A}&kind=wall`);
    await waitFor(() => expect(composes.length).toBe(1));
    await openAdjust();
    await screen.findByRole("checkbox", { name: "Skirting" });

    answer = () => reply({ detail: "no tile for you" }, 500);
    await userEvent.selectOptions(screen.getByLabelText("Pattern"), "staggered");
    await waitFor(() => expect(composes.length).toBe(2));
    await screen.findByText(/no tile for you/);
    expect(box()).toBeNull();
  });

  it("ignores an answer that arrives after a newer request", async () => {
    let late!: () => void;
    const held = new Promise<void>((done) => (late = done));
    answer = (n) => {
      if (n === 1) return held.then(() => answering("off")); // the older request, answered last
      if (n === 2) return answering("none"); // the newer one
      return undefined;
    };
    await openRoom(`#room=${ROOM_A}&kind=wall`);
    await waitFor(() => expect(composes.length).toBe(1));
    await openAdjust();
    await userEvent.click(await screen.findByRole("checkbox", { name: "Skirting" }));
    await waitFor(() => expect(composes.length).toBe(2)); // on its way, not answered
    fireEvent.change(screen.getByLabelText("Pattern"), { target: { value: "staggered" } });
    await waitFor(() => expect(composes.length).toBe(3));
    await waitFor(() => expect(box()).toBeNull()); // the newer answer: none

    late();
    await new Promise((r) => setTimeout(r, 30));
    expect(box()).toBeNull(); // the older "off" did not bring it back
  });

  it("starts a second room, opened from another link, with the skirting on", async () => {
    await openRoom(`#room=${ROOM_A}&kind=wall&skirting=off`);
    await waitFor(() => expect(composes.length).toBe(1));
    expect(composes[0].roomId).toBe(ROOM_A);
    expect(sent(0)).toBe(false); // the link's own setting
    await waitFor(() => expect(window.location.hash).toContain("&skirting=off&layers="));

    await go(`#room=${ROOM_B}&kind=wall`);
    await waitFor(() => expect(composes.some((c) => c.roomId === ROOM_B)).toBe(true));
    const b = composes.find((c) => c.roomId === ROOM_B)!;
    expect(b.body.skirting).toBe(true);
    await waitFor(() => expect(window.location.hash.startsWith(`#room=${ROOM_B}&kind=wall&layers=`)).toBe(true));
    expect(window.location.hash).not.toContain("skirting");
  });

  it("shows the box under Wall and under Floor, and not under Countertop", async () => {
    await openRoom(`#room=${ROOM_FULL}&kind=wall`);
    await settledAfter(1);
    const tabs = () => document.querySelector(".room-view .kind-tabs") as HTMLElement;
    const tray = () => document.querySelector(".room-view .tray") as HTMLElement;

    // Wall: the layer the link opened with
    await userEvent.click(await screen.findByText("Adjust wall tiles"));
    expect(screen.getByRole("checkbox", { name: "Skirting" })).toBeInTheDocument();

    // Floor: pick the tile for it
    await userEvent.click(within(tabs()).getByRole("button", { name: "Floor tiles" }));
    await userEvent.click(within(tray()).getByTitle(/Aqua/));
    await settledAfter(2);
    await userEvent.click(await screen.findByText("Adjust floor tiles"));
    expect(screen.getByRole("checkbox", { name: "Skirting" })).toBeInTheDocument();

    // Countertop: its panel is there (the slab edge) and the compose answered "on", but no skirting
    await userEvent.click(within(tabs()).getByRole("button", { name: "Countertops" }));
    await userEvent.click(within(tray()).getByTitle(/Aqua/));
    await settledAfter(3);
    await userEvent.click(await screen.findByText("Adjust countertop"));
    expect(screen.getByText("Slab edge")).toBeInTheDocument();
    expect(box()).toBeNull();
    expect(composes.every((c) => c.roomId === ROOM_FULL)).toBe(true);
  });

  it("starts the room a new photo makes with the skirting on", async () => {
    await openRoom(`#room=${ROOM_A}&kind=wall&skirting=off`);
    await settledAfter(1);
    expect(sent(0)).toBe(false);

    await userEvent.upload(fileInput("New photo"), photo());
    await waitFor(() => expect(composes.some((c) => c.roomId === ROOM_B)).toBe(true));
    expect(composes.find((c) => c.roomId === ROOM_B)!.body.skirting).toBe(true);
    await waitFor(() => expect(window.location.hash.startsWith(`#room=${ROOM_B}&kind=wall&layers=`)).toBe(true));
    expect(window.location.hash).not.toContain("skirting");
  });

  it("starts the room opened after Start over with the skirting on", async () => {
    await openRoom(`#room=${ROOM_A}&kind=wall&skirting=off`);
    await settledAfter(1);
    expect(sent(0)).toBe(false);

    // a photo the browser cannot shrink: the room stays, with the page's way out
    vi.mocked(downscaleImage).mockRejectedValueOnce(new Error("no canvas"));
    await userEvent.upload(fileInput("New photo"), photo());
    await userEvent.click(await screen.findByRole("button", { name: "Choose another photo" }));

    // back at the start: a photo is taken and a new room is scanned
    const start = document.querySelector(".room-start") as HTMLElement;
    await userEvent.upload(start.querySelector<HTMLInputElement>("label:not(.only-touch) input[type=file]")!, photo());
    await waitFor(() => expect(composes.some((c) => c.roomId === ROOM_B)).toBe(true));
    expect(composes.find((c) => c.roomId === ROOM_B)!.body.skirting).toBe(true);
    await waitFor(() => expect(window.location.hash.startsWith(`#room=${ROOM_B}&kind=wall&layers=`)).toBe(true));
    expect(window.location.hash).not.toContain("skirting");
  });
});
