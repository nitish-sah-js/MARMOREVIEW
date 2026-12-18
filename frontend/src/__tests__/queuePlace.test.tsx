/**
 * The upload's place in the line: the GPU scans one room at a time, so while an upload
 * waits the scanning overlay says how many rooms are ahead of it. Asking never fails or
 * delays the upload, and stops when the upload ends.
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Marble } from "../api";
import { AuthProvider } from "../auth";
import { RoomView } from "../pages/RoomView";

vi.mock("../lib/image", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../lib/image")>()),
  downscaleImage: vi.fn(async (f: Blob) => f),
}));
// the page asks every second and a half: the test does not wait that long
vi.mock("../lib/roomUpload", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../lib/roomUpload")>()),
  QUEUE_ASK_MS: 15,
}));

const tile = {
  id: "cccccccccccccccc", name: "Aqua", image_url: "/files/marbles/c.jpg", width_mm: 600, height_mm: 600,
  finish: "polished", surfaces: ["floor"], owner_id: "u1", thickness_mm: 20, overhang_mm: 20,
  edge_profile: "square",
} as unknown as Marble;

const reply = (data: unknown, status = 200) =>
  ({ ok: status < 400, status, statusText: "OK", json: async () => data }) as unknown as Response;

let answerRoom: (room: unknown) => void = () => {};
let asked: string[] = [];
let ahead: (number | null | "fails")[] = [];
let sentTicket = "";

beforeEach(() => {
  asked = [];
  ahead = [];
  sentTicket = "";
  URL.createObjectURL = vi.fn(() => "blob:preview");
  URL.revokeObjectURL = vi.fn();
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const url = String(input);
    if (url.startsWith("/api/auth/me")) return reply({ detail: "Not signed in" }, 401);
    if (url === "/api/rooms" && init?.method === "POST") {
      sentTicket = String((init.body as FormData).get("ticket"));
      return new Promise<Response>((r) => { answerRoom = (room) => r(reply(room)); });
    }
    if (url.startsWith("/api/scan-queue/")) {
      asked.push(url);
      const next = ahead.length > 1 ? ahead.shift()! : ahead[0] ?? null;
      if (next === "fails") return reply({ detail: "Something went wrong on the server." }, 500);
      return reply({ ahead: next });
    }
    return reply([]);
  }));
});

afterEach(() => {
  vi.unstubAllGlobals();
  window.location.hash = "";
});

async function upload() {
  render(
    <AuthProvider>
      <RoomView onBack={() => undefined} onChangeRoom={() => undefined} products={[tile]} initial={{ product: tile, kind: "floor" }} onFix={() => {}} />
    </AuthProvider>,
  );
  const input = screen.getByText("Upload a photo").closest("label")!.querySelector("input")!;
  await userEvent.upload(input, new File(["x"], "room.jpg", { type: "image/jpeg" }));
}

const scanned = { id: "aaaaaaaaaaaaaaaa", image_url: "/files/rooms/a.jpg", width: 800, height: 600, preset: null, scan: { status: "ok", surfaces: [] } };

describe("the upload's place in the line", () => {
  it("says how many rooms are ahead, then that it is scanning", async () => {
    ahead = [3, 1, 0];
    await upload();

    expect(await screen.findByText(/3 rooms ahead of yours/)).toBeInTheDocument();
    expect(await screen.findByText(/1 room ahead of yours/)).toBeInTheDocument();
    expect(await screen.findByText("Scanning your room… about 15 seconds")).toBeInTheDocument();
    // it asked about the ticket it sent with the photo
    expect(sentTicket).toMatch(/^[A-Za-z0-9_-]{8,64}$/);
    expect(new Set(asked)).toEqual(new Set([`/api/scan-queue/${sentTicket}`]));
    answerRoom(scanned);
  });

  it("stops asking when the upload ends", async () => {
    ahead = [2];
    await upload();
    await screen.findByText(/2 rooms ahead of yours/);

    answerRoom(scanned);
    await waitFor(() => expect(screen.queryByText(/ahead of yours/)).toBeNull());
    const after = asked.length;
    await new Promise((r) => setTimeout(r, 80));
    expect(asked.length).toBe(after);
  });

  it("is not troubled by an ask that fails", async () => {
    ahead = ["fails"];
    await upload();

    await waitFor(() => expect(asked.length).toBeGreaterThan(1));
    expect(screen.getByText("Scanning your room… about 15 seconds")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).toBeNull();
    answerRoom(scanned);
    await waitFor(() => expect(screen.getByText("New photo").closest("label")).not.toHaveClass("disabled"));
  });
});
