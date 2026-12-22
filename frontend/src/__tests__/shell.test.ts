/**
 * The app's own state: which page is shown, which tile is picked, which room is open,
 * whether the editor is. One reducer holds it, so every way from one state to the next
 * is written down once and can be tested without a browser.
 */
import { describe, expect, it } from "vitest";

import type { Marble, Room, Scan } from "../api";
import { initialShell, isHome, pageOf, shellReducer, type Shell } from "../lib/shell";

const tile = { id: "m1", name: "Carrara", surfaces: ["floor", "wall"] } as unknown as Marble;
const other = { id: "m2", name: "Nero", surfaces: ["countertop"] } as unknown as Marble;
const scan = { status: "ok", surfaces: [] } as unknown as Scan;
const room = (id: string) => ({ id, image_url: `/files/rooms/${id}.jpg`, width: 800, height: 600, scan }) as Room;

const start: Shell = initialShell("");

describe("pageOf", () => {
  it("reads the page from the address", () => {
    expect(pageOf("#admin")).toBe("admin");
    expect(pageOf("#demo-rooms")).toBe("demo-rooms");
    expect(pageOf("#seller")).toBe("seller");
    expect(pageOf("#login")).toBe("login");
    expect(pageOf("#signup")).toBe("login");
    expect(pageOf("")).toBe("customer");
  });

  it("takes a room link or a tile link for the room view's page", () => {
    expect(pageOf("#room=abc&kind=floor")).toBe("customer");
    expect(pageOf("#tile=m1")).toBe("customer");
  });
});

describe("the app's state", () => {
  it("starts on the catalogue of the page the address names", () => {
    expect(start).toMatchObject({ page: "customer", browsing: true, picked: null, fixing: null, restore: null });
    expect(initialShell("#seller").page).toBe("seller");
  });

  it("opens the room view on a picked tile, and closes an editor left open", () => {
    const fixing = shellReducer(shellReducer(start, { type: "pick", product: tile, kind: "floor" }), {
      type: "fix",
      room: room("r1"),
      kind: "wall",
    });
    expect(fixing.fixing?.room.id).toBe("r1");
    const picked = shellReducer(fixing, { type: "pick", product: other, kind: "countertop" });
    expect(picked.picked).toEqual({ product: other, kind: "countertop" });
    expect(picked.fixing).toBeNull();
    expect(picked.browsing).toBe(false);
  });

  it("goes back to the products and keeps the pick (the room stays mounted behind them)", () => {
    const picked = shellReducer(start, { type: "pick", product: tile, kind: "floor" });
    const back = shellReducer(picked, { type: "browse" });
    expect(back.browsing).toBe(true);
    expect(back.picked).toEqual(picked.picked);
  });

  it("forgets a photo started before when a room is opened: the new room view would upload it again", () => {
    const file = new File(["x"], "room.jpg");
    const started = shellReducer(start, { type: "startRoom", file, product: tile, kind: "floor", visit: "v1" });
    expect(started.start).toMatchObject({ n: 1, visit: "v1" });
    const opened = shellReducer(started, { type: "restore", room: room("r1"), layers: [], product: tile, kind: "floor" });
    expect(opened.start).toBeNull();
  });

  it("gives every restored room a new number, so a second link opens a second room view", () => {
    const first = shellReducer(start, { type: "restore", room: room("r1"), layers: [], product: tile, kind: "floor" });
    expect(first.restore).toMatchObject({ n: 1 });
    expect(first.restore?.room.id).toBe("r1");
    const withEditor = shellReducer(first, { type: "fix", room: room("r1"), kind: "floor" });
    const second = shellReducer(withEditor, { type: "restore", room: room("r2"), layers: [], product: tile, kind: "wall" });
    expect(second.restore).toMatchObject({ n: 2 });
    expect(second.restore?.room.id).toBe("r2");
    // an editor open on the room shown before belongs to that room
    expect(second.fixing).toBeNull();
    expect(second.picked).toEqual({ product: tile, kind: "wall" });
    expect(second.browsing).toBe(false);
  });

  it("opens a tile from its link in the room view", () => {
    const opened = shellReducer(start, { type: "openTile", product: tile, kind: "wall" });
    expect(opened).toMatchObject({ picked: { product: tile, kind: "wall" }, browsing: false, fixing: null });
  });

  it("hands the editor's result to the room view, numbered, and closes the editor", () => {
    const fixing = shellReducer(start, { type: "fix", room: room("r1"), kind: "wall" });
    const once = shellReducer(fixing, { type: "fixDone", scan, roomId: "r1", kind: "wall", replaced: "wall-2" });
    expect(once.fixing).toBeNull();
    expect(once.scanPatch).toEqual({ roomId: "r1", scan, kind: "wall", n: 1, replaced: "wall-2" });
    const again = shellReducer(shellReducer(once, { type: "fix", room: room("r1"), kind: "floor" }), {
      type: "fixDone",
      scan,
      roomId: "r1",
      kind: "floor",
    });
    expect(again.scanPatch).toMatchObject({ kind: "floor", n: 2 });
  });

  it("hands over a save that answers after the editor was closed", () => {
    // Save, then "Back to my room" before the server answers: the surface is saved on the
    // server, so the room view must get it (it kept the old scan until a reload).
    const fixing = shellReducer(start, { type: "fix", room: room("r1"), kind: "wall" });
    const closed = shellReducer(fixing, { type: "fixCancel" });
    const late = shellReducer(closed, { type: "fixDone", scan, roomId: "r1", kind: "wall" });
    expect(late.scanPatch).toEqual({ roomId: "r1", scan, kind: "wall", n: 1 });
    expect(late.fixing).toBeNull();
  });

  it("hands over the room and the kind of the editor that saved, not of one opened since", () => {
    const first = shellReducer(start, { type: "fix", room: room("r1"), kind: "wall" });
    const second = shellReducer(first, { type: "fix", room: room("r2"), kind: "floor" });
    const late = shellReducer(second, { type: "fixDone", scan, roomId: "r1", kind: "wall" });
    expect(late.scanPatch).toEqual({ roomId: "r1", scan, kind: "wall", n: 1 });
  });

  it("closes the editor without a result", () => {
    const fixing = shellReducer(start, { type: "fix", room: room("r1"), kind: "wall" });
    expect(shellReducer(fixing, { type: "fixCancel" }).fixing).toBeNull();
    expect(shellReducer(fixing, { type: "fixCancel" }).scanPatch).toBeNull();
  });

  it("closes a room the admin deleted, if it is the one open", () => {
    const open = shellReducer(start, { type: "restore", room: room("r1"), layers: [], product: tile, kind: "floor" });
    const fixing = shellReducer(open, { type: "fix", room: room("r1"), kind: "floor" });
    const gone = shellReducer(fixing, { type: "roomDeleted", id: "r1" });
    expect(gone).toMatchObject({ restore: null, picked: null, fixing: null, browsing: true });
  });

  it("leaves everything as it is when another room is deleted", () => {
    const open = shellReducer(start, { type: "restore", room: room("r1"), layers: [], product: tile, kind: "floor" });
    expect(shellReducer(open, { type: "roomDeleted", id: "r9" })).toBe(open);
  });

  it("changes the page and the catalogue's tab", () => {
    expect(shellReducer(start, { type: "page", page: "admin" }).page).toBe("admin");
    expect(shellReducer(start, { type: "catalogueKind", kind: "wall" }).catalogueKind).toBe("wall");
  });
});

describe("isHome", () => {
  it("is the bare address only: a room link or a tile link is for the sign-in page", () => {
    expect(isHome("")).toBe(true);
    expect(isHome("#")).toBe(true);
    for (const hash of ["#login", "#signup", "#seller", "#room=abc&kind=floor", "#tile=m1"]) expect(isHome(hash)).toBe(false);
  });
});
