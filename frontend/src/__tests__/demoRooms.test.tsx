/**
 * The admin's demo rooms: a photo becomes a scanned room nobody has yet, is named and given to
 * every seller, or to some of them, seller by seller.
 */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { demoTabs } from "../lib/demoRooms";
import { DemoRooms } from "../pages/DemoRooms";

vi.mock("../lib/image", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../lib/image")>()),
  downscaleImage: vi.fn(async (f: Blob) => f),
}));

const room = (id: string, name: string, more: Record<string, unknown> = {}) => ({
  id, name, category: "Kitchen", shared: true, everyone: false, sellers: [] as string[], scan_status: "ok",
  surfaces: 3, hand_surfaces: 1, image_url: `/files/rooms/${id}.jpg`, width: 800, height: 600, ...more,
});
const seller = (id: string, shop_name: string, more: Record<string, unknown> = {}) => ({
  id, shop_name, email: `${id}@example.com`, role: "seller", display_name: "", is_active: true, products: 1, ...more,
});

interface Call { what: string; body: unknown }
let calls: Call[] = [];
let failGiving = false;
const reply = (data: unknown, status = 200) =>
  ({ ok: status < 400, status, statusText: "x", json: async () => data }) as unknown as Response;
const sent = (what: string) => calls.filter((c) => c.what === what).map((c) => c.body);

beforeEach(() => {
  calls = [];
  failGiving = false;
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const what = `${init?.method ?? "GET"} ${input}`;
    const body = typeof init?.body === "string" ? JSON.parse(init.body) : undefined;
    calls.push({ what, body });
    if (what === "GET /api/admin/demo-rooms")
      return reply([room("r1", "Kitchen one"), room("r2", "Bath two", { everyone: true }), room("r3", "Hall three", { sellers: ["s1"] })]);
    if (what === "GET /api/admin/sellers")
      return reply([seller("s1", "Stone House"), seller("s2", "Tile Yard"), seller("a1", "Us", { role: "admin" }), seller("s3", "Gone", { is_active: false })]);
    if (what === "POST /api/rooms") return reply({ id: "new1", scan: { status: "ok", surfaces: [] } });
    if (what.startsWith("PUT /api/admin/demo-rooms/")) return reply(room(input.split("/").pop()!, body.name, body));
    if (what.startsWith("PUT /api/admin/sellers/")) return failGiving ? reply({ detail: "no such demo room" }, 404) : reply(body);
    return reply({ ok: true });
  }));
});
afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const card = (name: string) => screen.getByDisplayValue(name).closest("figure") as HTMLElement;

describe("the admin's demo rooms", () => {
  it("scans a photo into a room nobody has yet, to be checked in the room view", async () => {
    const { container } = render(<DemoRooms />);
    await screen.findByDisplayValue("Kitchen one");
    const upload = container.querySelector(".button.primary input") as HTMLInputElement;
    await userEvent.upload(upload, new File(["x"], "room.jpg", { type: "image/jpeg" }));
    const added = within((await screen.findByDisplayValue("New room")).closest("figure") as HTMLElement);
    expect(sent("PUT /api/admin/demo-rooms/new1")).toEqual([{ name: "New room", category: "", everyone: false }]);
    expect(added.getByText(/nobody has it yet/)).toBeInTheDocument();
    expect(added.getByRole("link", { name: "Check and edit" })).toHaveAttribute("href", "#room=new1");
  });

  it("saves a name when the field is left, and only when it changed", async () => {
    render(<DemoRooms />);
    const name = await screen.findByDisplayValue("Kitchen one");
    await userEvent.click(name);
    await userEvent.tab();
    await userEvent.clear(name);
    await userEvent.tab();
    expect(name).toHaveValue("Kitchen one"); // a room needs a name
    expect(sent("PUT /api/admin/demo-rooms/r1")).toEqual([]);
    await userEvent.clear(name);
    await userEvent.type(name, "Island{Enter}");
    await waitFor(() => expect(sent("PUT /api/admin/demo-rooms/r1")).toEqual([{ name: "Island", category: "Kitchen", everyone: false }]));
  });

  it("keeps a name typed just before its kind is chosen", async () => {
    render(<DemoRooms />);
    const name = await screen.findByDisplayValue("Kitchen one");
    await userEvent.clear(name);
    await userEvent.type(name, "Island"); // the field is left by going to the next one
    await userEvent.selectOptions(within(card("Island")).getByLabelText("Kind of room"), "Outdoor");
    await waitFor(() => expect(sent("PUT /api/admin/demo-rooms/r1").pop()).toEqual({ name: "Island", category: "Outdoor", everyone: false }));
    expect(card("Island")).toBeInTheDocument();
  });

  it("gives a room to every seller, and deletes one after asking", async () => {
    render(<DemoRooms />);
    await screen.findByDisplayValue("Kitchen one");
    await userEvent.click(within(card("Kitchen one")).getByLabelText("Every seller"));
    await waitFor(() => expect(sent("PUT /api/admin/demo-rooms/r1")).toEqual([{ name: "Kitchen one", category: "Kitchen", everyone: true }]));
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    await userEvent.click(screen.getByRole("button", { name: "Delete Hall three" }));
    expect(sent("DELETE /api/admin/rooms/r3")).toEqual([]);
    confirm.mockReturnValue(true);
    await userEvent.click(screen.getByRole("button", { name: "Delete Hall three" }));
    await waitFor(() => expect(screen.queryByDisplayValue("Hall three")).toBeNull());
  });

  it("says how many rooms each seller has, and gives them one by one, all or none", async () => {
    render(<DemoRooms />);
    const stone = await screen.findByRole("radio", { name: /Stone House/ });
    expect(screen.getAllByRole("radio").map((r) => r.textContent)).toEqual(["Stone House2 of 3", "Tile Yard1 of 3"]);
    expect(screen.getByRole("checkbox", { name: /Bath two/ })).toBeDisabled(); // every seller has it

    await userEvent.click(screen.getByRole("checkbox", { name: "Kitchen one" }));
    expect(stone).toHaveTextContent("3 of 3");
    await userEvent.click(screen.getByRole("checkbox", { name: "Hall three" }));
    await waitFor(() => expect(sent("PUT /api/admin/sellers/s1/demo-rooms")).toEqual([{ room_ids: ["r3", "r1"] }, { room_ids: ["r1"] }]));

    await userEvent.click(screen.getByRole("radio", { name: /Tile Yard/ }));
    await userEvent.click(screen.getByRole("button", { name: "All" }));
    await userEvent.click(screen.getByRole("button", { name: "None" }));
    await waitFor(() => expect(sent("PUT /api/admin/sellers/s2/demo-rooms")).toEqual([{ room_ids: ["r1", "r2", "r3"] }, { room_ids: [] }]));
    expect(screen.getByRole("radio", { name: /Tile Yard/ })).toHaveTextContent("1 of 3");
  });

  it("shows what the server has again when giving a room failed", async () => {
    failGiving = true;
    render(<DemoRooms />);
    await userEvent.click(await screen.findByRole("checkbox", { name: "Kitchen one" }));
    expect(await screen.findByText("no such demo room")).toBeInTheDocument();
    expect(screen.getByRole("checkbox", { name: "Kitchen one" })).not.toBeChecked();
  });
});

describe("the tabs of the first screen", () => {
  it("has the kinds that have a room, a kind nobody lists under Other", () => {
    const p = (name: string, category?: string, shared = true) => ({ id: name, name, category, shared, image_url: "", width: 1, height: 1 });
    const tabs = demoTabs([p("a", "Outdoor"), p("b", "Kitchen"), p("c", "Garage"), p("d"), p("own", "Kitchen", false)]);
    expect(tabs.map((t) => [t.name, t.rooms.length])).toEqual([["All", 4], ["Kitchen", 1], ["Outdoor", 1], ["Other", 2]]);
  });
});
