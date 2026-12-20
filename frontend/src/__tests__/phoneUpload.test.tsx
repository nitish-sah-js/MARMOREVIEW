/**
 * A room photo from the phone: the QR on the computer's first screen, and the page it opens
 * on the phone.
 */
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { AuthProvider } from "../auth";
import { PHONE_ASK_MS, parsePhoneLink, phoneLink, photoForComputer } from "../lib/phoneUpload";
import { qrPath } from "../lib/qr";

vi.mock("../lib/image", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../lib/image")>()),
  downscaleImage: vi.fn(async (f: Blob) => f),
  shrinkForUpload: vi.fn(async () => new File(["small"], "a.jpg", { type: "image/jpeg" })),
}));

const CODE = "abcdefghijklmnopqrstuvwxyz0123456789-_ABCDE";
const seller = { id: "u1", email: "a@example.com", role: "seller", display_name: "Ana", shop_name: "", is_active: true };
const tile = {
  id: "cccccccccccccccc", name: "Aqua", image_url: "/files/marbles/c.jpg", width_mm: 600, height_mm: 600,
  finish: "polished", surfaces: ["floor"], owner_id: "u1", thickness_mm: 20, overhang_mm: 20, edge_profile: "square",
};
const reply = (data: unknown, status = 200) =>
  ({
    ok: status < 400, status, statusText: "x", json: async () => data,
    blob: async () => new Blob(["from the phone"], { type: "image/jpeg" }),
  }) as unknown as Response;

let signedIn = true;
let products: unknown[] = [tile];
let publicUrl: string | null = "https://shop.example";
let state = "waiting";
let stateStatus = 200;
let phoneStatus = 200;
let asked: string[] = [];
let sent: { code: string | null; body: unknown }[] = [];
const count = (what: string) => asked.filter((a) => a === what).length;

beforeEach(() => {
  signedIn = true;
  products = [tile];
  publicUrl = "https://shop.example";
  state = "waiting";
  stateStatus = phoneStatus = 200;
  asked = [];
  sent = [];
  window.location.hash = "";
  URL.createObjectURL = vi.fn(() => "blob:room");
  URL.revokeObjectURL = vi.fn();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string, init?: RequestInit) => {
      const url = String(input);
      const what = `${init?.method ?? "GET"} ${url}`;
      asked.push(what);
      if (url === "/api/auth/me") return signedIn ? reply(seller) : reply({ detail: "sign in first" }, 401);
      if (url === "/api/marbles") return reply(products);
      if (what === "POST /api/phone-upload") return reply({ id: "link1", code: CODE, public_url: publicUrl });
      if (what === "GET /api/phone-upload/link1") return reply({ state }, stateStatus);
      if (url === "/api/phone-upload/opened" || url === "/api/phone-upload/photo") {
        if (url.endsWith("photo")) sent.push({ code: new Headers(init?.headers).get("X-Phone-Code"), body: init?.body });
        return reply(phoneStatus < 400 ? { ok: true } : { detail: "refused" }, phoneStatus);
      }
      if (what === "POST /api/rooms") return reply({ detail: "no scan in this test" }, 503);
      return reply([]);
    }),
  );
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  window.location.hash = "";
});

const open = () =>
  render(
    <AuthProvider>
      <App />
    </AuthProvider>,
  );
const QR = { name: "QR code for your phone" };
/** The computer asks again. */
const nextAsk = () => act(async () => void (await vi.advanceTimersByTimeAsync(PHONE_ASK_MS + 50)));
const goTo = (hash: string) =>
  act(async () => {
    window.location.hash = hash;
    window.dispatchEvent(new HashChangeEvent("hashchange"));
  });

describe("the computer", () => {
  beforeEach(() => void vi.useFakeTimers({ shouldAdvanceTime: true }));

  it("shows a QR, says when the phone is there, and opens the room with its photo, once", async () => {
    open();
    await screen.findByRole("img", QR);
    state = "opened";
    await nextAsk();
    expect(screen.getByText("Phone connected")).toBeInTheDocument();
    state = "arrived";
    await nextAsk();
    await waitFor(() => expect(count("POST /api/rooms")).toBe(1));
    expect(await screen.findByRole("button", { name: /Back to products/ })).toBeInTheDocument();
    expect(count("DELETE /api/phone-upload/link1")).toBe(1);
    await nextAsk();
    expect(count("POST /api/rooms")).toBe(1);
    expect(count("GET /api/phone-upload/link1/photo")).toBe(1);
  });

  it("makes a new code when the old one ended", async () => {
    open();
    await screen.findByRole("img", QR);
    stateStatus = 404;
    await nextAsk();
    expect(count("POST /api/phone-upload")).toBe(2);
  });

  it("ends the code when the first screen is left", async () => {
    open();
    await screen.findByRole("img", QR);
    await goTo("#seller");
    await waitFor(() => expect(count("DELETE /api/phone-upload/link1")).toBe(1));
  });

  it("shows no dead QR on localhost when the server was not told its address", async () => {
    publicUrl = null; // jsdom is at localhost
    open();
    expect(await screen.findByText("Uploading from a phone is not set up here")).toBeInTheDocument();
    expect(screen.queryByRole("img", QR)).toBeNull();
  });

  it("asks for a tile instead of showing a QR when there is none", async () => {
    products = [];
    open();
    expect(await screen.findByText("Uploading from your phone needs a tile first")).toBeInTheDocument();
    expect(count("POST /api/phone-upload")).toBe(0);
  });

  it("has no QR on a phone: the camera instead", async () => {
    vi.stubGlobal("matchMedia", (q: string) => ({
      matches: q === "(pointer: coarse)", addEventListener: () => {}, removeEventListener: () => {},
    }));
    open();
    expect(await screen.findByText("Take a photo")).toBeInTheDocument();
    await waitFor(() => expect(count("GET /api/marbles")).toBeGreaterThan(0));
    expect(screen.queryByText(/Scan QR/)).toBeNull();
    expect(count("POST /api/phone-upload")).toBe(0);
  });
});

describe("the phone", () => {
  beforeEach(() => {
    signedIn = false;
    window.location.hash = `#phone=${CODE}`;
  });
  const photo = () => new File(["room"], "room.jpg", { type: "image/jpeg" });

  it("sends the photo with the code and no account, then says to go on at the computer", async () => {
    open();
    const file = photo();
    await userEvent.upload(await screen.findByLabelText("Take a photo"), file);
    expect(await screen.findByText("Photo sent")).toBeInTheDocument();
    expect(sent).toHaveLength(1);
    expect(sent[0].code).toBe(CODE);
    expect(sent[0].body).toBe(file); // the original, its EXIF with it
    expect(screen.queryByRole("img", QR)).toBeNull();
  });

  it("says so when the code has ended", async () => {
    phoneStatus = 401;
    open();
    expect(await screen.findByText("This code has ended")).toBeInTheDocument();
  });

  it("lets another photo be tried when one was refused", async () => {
    open();
    const choose = await screen.findByLabelText("Choose a photo");
    phoneStatus = 400;
    await userEvent.upload(choose, photo());
    expect(await screen.findByText("refused")).toBeInTheDocument();
    expect(screen.getByLabelText("Choose a photo")).toBeInTheDocument();
  });

  it("stays signed in on a phone that is, when the code has ended", async () => {
    signedIn = true;
    phoneStatus = 401;
    open();
    await screen.findByText("This code has ended");
    await goTo("");
    expect(await screen.findByRole("heading", { name: /Transform Your Space/ })).toBeInTheDocument();
  });
});

describe("the link and the photo", () => {
  it("gives the phone an address it can reach", () => {
    const at = (url: string) => new URL(url);
    expect(phoneLink(CODE, null, at("https://shop.example/"))).toBe(`https://shop.example/#phone=${CODE}`);
    expect(phoneLink(CODE, "https://shop.example", at("http://localhost:8000"))).toBe(`https://shop.example/#phone=${CODE}`);
    expect(phoneLink(CODE, null, at("http://127.0.0.1:8000"))).toBeNull();
  });

  it("reads the code back, and tells a broken one from another address", () => {
    expect(parsePhoneLink(`#phone=${CODE}`)).toBe(CODE);
    expect(parsePhoneLink("#phone=x y")).toBe("");
    expect(parsePhoneLink("#room=abc")).toBeNull();
  });

  it("converts a photo the computer could not open", async () => {
    const sentAs = await photoForComputer(new File(["x"], "a.heic", { type: "image/heic" }));
    expect(sentAs.type).toBe("image/jpeg");
  });

  it("draws a QR with its quiet margin", () => {
    const { side, d } = qrPath(`https://shop.example/#phone=${CODE}`);
    expect((side - 8 - 17) % 4).toBe(0); // a QR's side is 17 + 4 x its version
    expect(d.startsWith("M4 4h1v1h-1z")).toBe(true); // the corner of the first finder
  });
});
