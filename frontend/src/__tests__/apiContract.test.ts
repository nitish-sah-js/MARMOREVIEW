/**
 * Every call the browser makes must be a route the server has, with the method the
 * route answers to. The client names its routes by hand, so nothing else stops a PUT
 * sent to a PATCH route (the profile and the admin's seller buttons answered 405).
 *
 * `__fixtures__/routes.json` is the server's own list, written and kept true by the
 * backend's `tests/test_routes_fixture.py`.
 */
import { readFileSync } from "node:fs";
import { resolve } from "node:path";

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "../api";

// read like the parity fixture: from the file, as the backend wrote it
const routes: string[] = JSON.parse(readFileSync(resolve(process.cwd(), "src/__fixtures__/routes.json"), "utf-8"));

const ID = "ID";
const file = new File(["x"], "a.jpg", { type: "image/jpeg" });
const quad: [number, number][] = [
  [0, 0],
  [10, 0],
  [10, 10],
  [0, 10],
];

/**
 * One call of every method. The type makes a new method without a row here a
 * compile error, so a call cannot be added without being checked.
 */
const ARGS: { [K in keyof typeof api]: Parameters<(typeof api)[K]> } = {
  me: [],
  signup: [{ email: "a@example.com", password: "p" }],
  login: [{ email: "a@example.com", password: "p" }],
  logout: [],
  updateProfile: [{ display_name: "A" }],
  changePassword: [{ current_password: "a", new_password: "b" }],
  listMarbles: [],
  getMarble: [ID],
  createMarble: [new FormData()],
  updateMarble: [ID, { name: "A" }],
  replaceMarblePhoto: [ID, file],
  deleteMarble: [ID],
  detectTile: [file],
  previewTile: [file, [[0, 0], [1, 0], [1, 1], [0, 1]], 2],
  listSellers: [],
  updateSeller: [ID, { is_active: false }],
  resetSellerPassword: [ID, "p"],
  listAllMarbles: ["seller-1"],
  adminTraining: [],
  roomSellers: [],
  adminRooms: ["seller-1", 50],
  sharePreset: [ID, "Showroom"],
  demoRooms: [],
  saveDemoRoom: [ID, { name: "Kitchen", category: "Kitchen", everyone: true }],
  giveDemoRooms: [ID, [ID]],
  tileUse: [],
  benchmarkStatus: [ID],
  benchmarkAdd: [ID],
  deleteRoom: [ID],
  benchmarkRemove: [ID],
  labelCheck: [ID],
  createRoom: [new FormData()],
  getRoom: [ID],
  queuePlace: [ID],
  createPhoneLink: [],
  phoneLinkState: [ID],
  phoneLinkPhoto: [ID],
  endPhoneLink: [ID],
  phoneOpened: ["code"],
  sendPhonePhoto: ["code", file],
  guestRoom: [],
  listPresets: [],
  openPreset: [ID],
  savePreset: [ID, "Kitchen"],
  removePreset: [ID],
  addSurface: [ID, { kind: "wall", mask_id: "m", quad, quad_width_mm: 1000 }],
  removeSurface: [ID, ID],
  saveSplits: [ID, ID, [], {}],
  compose: [ID, []],
  segment: [ID, [[1, 1]], [1], "floor"],
  segmentLoop: [ID, { polygon: quad, mode: "redraw", surface: "floor" }],
  segmentEdge: [ID, { line: [0, 0, 10, 10], base_mask_id: "m", surface: "floor" }],
  surfaceSelection: [ID, ID],
  render: [
    {
      room_id: "r",
      mask_id: "m",
      marble_id: "p",
      quad,
      quad_width_mm: 1000,
      layout: "straight",
      grout_mm: 2,
      grout_color: "#cccccc",
      rotation_deg: 0,
    },
  ],
};

/** Routes the browser does not call: the scripts and the tests use them, and the GPU workers. The surface
 *  map is a picture the browser loads as one (`hooks/useSurfaceMap.ts`; `surfaceMap.test.ts` holds its address). */
const NOT_CALLED_BY_THE_BROWSER = [
  "GET /api/health",
  "GET /api/rooms/{X}/scan",
  "GET /api/rooms/{X}/surface-map",
  "POST /api/workers/bye",
  "POST /api/workers/jobs/{X}/alive",
  "POST /api/workers/jobs/{X}/done",
  "POST /api/workers/next",
];

let sent: string[] = [];

beforeEach(() => {
  sent = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const path = url
        .split("?")[0]
        .split("/")
        .map((part) => (part === ID ? "{X}" : part))
        .join("/");
      sent.push(`${init?.method ?? "GET"} ${path}`);
      return { ok: true, status: 200, statusText: "OK", json: async () => ({}), blob: async () => new Blob() } as unknown as Response;
    }),
  );
});

afterEach(() => {
  vi.unstubAllGlobals();
});

async function callEvery(): Promise<Record<string, string>> {
  const made: Record<string, string> = {};
  for (const name of Object.keys(ARGS) as (keyof typeof api)[]) {
    sent = [];
    await (api[name] as (...args: unknown[]) => Promise<unknown>)(...ARGS[name]);
    expect(sent, `${name} makes one request`).toHaveLength(1);
    made[name] = sent[0];
  }
  return made;
}

describe("the browser's calls and the server's routes", () => {
  it("has a row for every call", () => {
    expect(Object.keys(ARGS).sort()).toEqual(Object.keys(api).sort());
  });

  it("sends every call to a route the server has, with the method it answers to", async () => {
    const made = await callEvery();
    const wrong = Object.entries(made)
      .filter(([, request]) => !routes.includes(request))
      .map(([name, request]) => `${name}: ${request}`);
    expect(wrong).toEqual([]);
  });

  it("calls every route the server has, but the ones the browser has no use for", async () => {
    const made = new Set(Object.values(await callEvery()));
    const unused = routes.filter((route) => !made.has(route));
    expect(unused.sort()).toEqual([...NOT_CALLED_BY_THE_BROWSER].sort());
  });
});
