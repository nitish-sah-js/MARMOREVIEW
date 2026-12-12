/**
 * The wait after a room photo is chosen: shrinking a 12-50 MP photo takes a moment on a
 * phone, so the page says so at once, and the photo buttons look (and are) disabled until
 * the room is scanned. The scan label says how long the scan takes.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Marble } from "../api";
import { AuthProvider } from "../auth";
import { downscaleImage } from "../lib/image";
import { RoomView } from "../pages/RoomView";
import { defaultTileName } from "../hooks/useOwnTile";

vi.mock("../lib/image", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../lib/image")>()),
  downscaleImage: vi.fn(async (f: Blob) => f),
}));

const tile = {
  id: "cccccccccccccccc", name: "Aqua", image_url: "/files/marbles/c.jpg", width_mm: 600, height_mm: 600,
  finish: "polished", surfaces: ["floor"], source: "customer", owner_id: null, thickness_mm: 20, overhang_mm: 20,
  edge_profile: "square",
} as unknown as Marble;

const reply = (data: unknown, status = 200) =>
  ({ ok: status < 400, status, statusText: "OK", json: async () => data }) as unknown as Response;

let answerRoom: (room: unknown) => void = () => {};

beforeEach(() => {
  URL.createObjectURL = vi.fn(() => "blob:preview");
  URL.revokeObjectURL = vi.fn();
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const url = String(input);
    if (url.startsWith("/api/auth/me")) return reply({ detail: "Not signed in" }, 401);
    if (url === "/api/rooms" && init?.method === "POST") return new Promise<Response>((r) => { answerRoom = (room) => r(reply(room)); });
    return reply([]);
  }));
});

afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

const photo = () => new File(["x"], "room.jpg", { type: "image/jpeg" });

describe("the room photo's wait", () => {
  it("says it is preparing the photo at once, and the buttons look disabled", async () => {
    let shrunk: (b: Blob) => void = () => {};
    vi.mocked(downscaleImage).mockImplementationOnce(() => new Promise<Blob>((r) => { shrunk = r; }));
    render(
      <AuthProvider>
        <RoomView products={[tile]} initial={{ product: tile, kind: "floor" }} onFix={() => {}} />
      </AuthProvider>,
    );
    const upload = screen.getByText("Upload a photo").closest("label")!;
    await userEvent.upload(upload.querySelector("input")!, photo());

    // still shrinking the photo: said on the start screen, both buttons disabled
    expect(await screen.findByText("Preparing your photo…")).toBeInTheDocument();
    expect(upload).toHaveClass("disabled");
    expect(upload.querySelector("input")).toBeDisabled();
    expect(screen.getByText("Take a photo").closest("label")).toHaveClass("disabled");

    // shrunk: the photo is on the stage and the scan says how long it takes
    shrunk(new Blob(["x"], { type: "image/jpeg" }));
    expect(await screen.findByText("Scanning your room… about 15 seconds")).toBeInTheDocument();
    const newPhoto = screen.getByText("New photo").closest("label")!;
    expect(newPhoto).toHaveClass("disabled");
    expect(newPhoto.querySelector("input")).toBeDisabled();

    // scanned: the buttons are back
    answerRoom({ id: "aaaaaaaaaaaaaaaa", image_url: "/files/rooms/a.jpg", width: 800, height: 600, scan: { status: "ok", surfaces: [] } });
    await waitFor(() => expect(screen.getByText("New photo").closest("label")).not.toHaveClass("disabled"));
    expect(screen.queryByText("Preparing your photo…")).toBeNull();
    // the server's copy has not loaded (jsdom loads no image): the local photo stays on the stage
    expect(screen.getByAltText("Your room")).toHaveAttribute("src", "blob:preview");
  });

  it("swaps to the server's photo once it has loaded", async () => {
    class LoadingImage {
      onload: (() => void) | null = null;
      onerror: (() => void) | null = null;
      set src(_: string) {
        setTimeout(() => this.onload?.(), 0);
      }
    }
    vi.stubGlobal("Image", LoadingImage);
    render(
      <AuthProvider>
        <RoomView products={[tile]} initial={{ product: tile, kind: "floor" }} onFix={() => {}} />
      </AuthProvider>,
    );
    await userEvent.upload(screen.getByText("Upload a photo").closest("label")!.querySelector("input")!, photo());
    await screen.findByText("Scanning your room… about 15 seconds");
    answerRoom({ id: "aaaaaaaaaaaaaaaa", image_url: "/files/rooms/a.jpg", width: 800, height: 600, scan: { status: "ok", surfaces: [] } });
    await waitFor(() => expect(screen.getByAltText("Your room")).toHaveAttribute("src", "/files/rooms/a.jpg"));
  });
});

describe("a customer's own tile", () => {
  it("gets a name that tells a floor tile from a wall tile", () => {
    expect(defaultTileName("floor", 600, 600)).toBe("My floor tile 600×600");
    expect(defaultTileName("wall", 300, 600)).toBe("My wall tile 300×600");
  });
});
