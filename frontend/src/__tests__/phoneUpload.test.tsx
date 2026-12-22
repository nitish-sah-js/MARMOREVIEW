/**
 * A room photo from the phone: the QR on the computer's first screen, and the page it opens
 * on the phone.
 */
import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { App } from "../App";
import { AuthProvider } from "../auth";
import { PHONE_ASK_MS, PHONE_SLOW_MS, parsePhoneLink, phoneLink, photoForComputer } from "../lib/phoneUpload";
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

const guest = { ...seller, id: "visit1", email: "", role: "guest", display_name: "", shop_name: "Ana Tiles" };
const theirRoom = {
  id: "eeeeeeeeeeeeeeee", image_url: "/files/rooms/e.jpg", width: 800, height: 600, preset: null, mine: false,
  scan: { status: "ok", surfaces: [{ id: "floor", kind: "floor", label: "Floor", splits: [], parts: {} }] },
};

let signedIn = true;
/** the phone may look at the tiles, and its visit has started */
let mayVisit = false;
let visiting = false;
let guestRooms: unknown[] = []; // one for each time it is asked; the last stays
let uploads: FormData[] = [];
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
  mayVisit = visiting = false;
  guestRooms = [null];
  uploads = [];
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
      if (url === "/api/auth/me" && visiting) return reply(guest);
      if (url === "/api/guest/room") return reply({ room: guestRooms.length > 1 ? guestRooms.shift() : guestRooms[0] });
      if (url === `/api/rooms/${theirRoom.id}`) return reply(theirRoom);
      if (url === "/api/auth/me") return signedIn ? reply(seller) : reply({ detail: "sign in first" }, 401);
      if (url === "/api/marbles") return reply(products);
      if (what === "POST /api/phone-upload") return reply({ id: "link1", code: CODE, public_url: publicUrl });
      if (what === "GET /api/phone-upload/link1") return reply({ state, visit: state === "waiting" ? null : "visit1" }, stateStatus);
      if (url === "/api/phone-upload/opened" || url === "/api/phone-upload/photo") {
        if (url.endsWith("photo")) sent.push({ code: new Headers(init?.headers).get("X-Phone-Code"), body: init?.body });
        visiting ||= mayVisit && phoneStatus < 400;
        return reply(phoneStatus < 400 ? { ok: true, visit: mayVisit } : { detail: "refused" }, phoneStatus);
      }
      if (what === "POST /api/rooms") uploads.push(init?.body as FormData);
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
    expect(uploads[0].get("visit")).toBe("visit1"); // the phone gets the scanned room too
    await nextAsk();
    expect(count("POST /api/rooms")).toBe(1);
    expect(count("GET /api/phone-upload/link1/photo")).toBe(1);
  });

  it("shows the QR large over the page when it is clicked, and goes on asking for the phone", async () => {
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Show the QR large" }));
    const dialog = screen.getByRole("dialog", { name: "Scan with your phone" });
    expect(within(dialog).getByRole("img", QR)).toBeInTheDocument();
    state = "opened";
    await nextAsk();
    expect(screen.getByRole("dialog", { name: "Phone connected" })).toBeInTheDocument();
    await userEvent.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("button", { name: "Show the QR large" })).toHaveFocus();

    await userEvent.click(screen.getByRole("button", { name: "Show the QR large" }));
    await userEvent.click(screen.getByRole("dialog").parentElement!); // beside it
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(count("POST /api/phone-upload")).toBe(1); // the same code all along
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

describe("the phone's visit", () => {
  beforeEach(() => {
    signedIn = false;
    mayVisit = true;
    window.location.hash = `#phone=${CODE}`;
  });
  const visualize = { name: "Visualize tiles on this phone" };

  it("opens the seller's tiles on the phone, without the seller's account", async () => {
    open();
    await userEvent.click(await screen.findByRole("button", visualize));
    expect(await screen.findByRole("heading", { name: /Transform Your Space/ })).toBeInTheDocument();
    const bar = within(screen.getByRole("banner"));
    expect(bar.getByText("Ana Tiles")).toBeInTheDocument();
    expect(bar.queryByRole("link", { name: "Open Digital Showroom" })).toBeNull();
    expect(bar.queryByRole("button", { name: "Account menu" })).toBeNull();
    expect(screen.queryByText(/Scan QR/)).toBeNull();
    expect(count("POST /api/phone-upload")).toBe(0);

    await userEvent.click(screen.getByRole("button", { name: "Try our products in your room" }));
    expect(await screen.findByText("Aqua")).toBeInTheDocument();
    await goTo("#seller"); // the seller's page is not a guest's
    expect(screen.queryByRole("button", { name: "Add a tile" })).toBeNull();
    expect(screen.getByText("Aqua")).toBeInTheDocument();
  });

  const send = async () =>
    userEvent.upload(await screen.findByLabelText("Take a photo"), new File(["room"], "room.jpg", { type: "image/jpeg" }));
  const inTheRoom = () => waitFor(() => expect(screen.getByAltText("Your room")).toHaveAttribute("src", theirRoom.image_url));

  it("opens the photo's own room by itself once it is scanned, not an earlier one, and offers no editor", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const earlier = { ...theirRoom, id: "dddddddddddddddd" };
    guestRooms = [earlier, earlier, earlier, theirRoom];
    open();
    await screen.findByRole("button", visualize);
    await send();
    expect(await screen.findByText("Photo sent")).toBeInTheDocument();
    expect(screen.queryByRole("button")).toBeNull(); // nothing leads away from the room that is coming
    await nextAsk();
    expect(screen.getByText("Photo sent")).toBeInTheDocument();
    await nextAsk();
    await inTheRoom();
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
    expect(screen.getAllByText("Aqua").length).toBeGreaterThan(0);
  });

  it("offers the tiles when the room does not come, and the room there once it does", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    open();
    await screen.findByRole("button", visualize);
    await send();
    await screen.findByText("Photo sent");
    await act(async () => void (await vi.advanceTimersByTimeAsync(PHONE_SLOW_MS + 50)));
    await userEvent.click(screen.getByRole("button", { name: "See the tiles meanwhile" }));
    expect(await screen.findByText("Upload your room photo")).toBeInTheDocument();
    guestRooms = [theirRoom];
    await nextAsk();
    await userEvent.click(await screen.findByRole("button", { name: "Continue with your room" }));
    await inTheRoom();
  });

  it("lays a tile picked from the list in the room there is, instead of asking for a photo again", async () => {
    visiting = true;
    guestRooms = [theirRoom];
    window.location.hash = "";
    open();
    await screen.findByRole("button", { name: "Continue with your room" });
    await userEvent.click(screen.getByRole("button", { name: "Try our products in your room" }));
    await userEvent.click(await screen.findByRole("button", { name: "See it in my room" }));
    await inTheRoom();
  });

  it("goes back to the room as it was left", async () => {
    visiting = true;
    guestRooms = [theirRoom];
    window.location.hash = "";
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Continue with your room" }));
    await inTheRoom();
    await userEvent.click(screen.getByRole("link", { name: "MarmorView home" }));
    await userEvent.click(await screen.findByRole("button", { name: "Continue with your room" }));
    await inTheRoom();
    expect(count(`GET /api/rooms/${theirRoom.id}`)).toBe(1); // not opened anew: its tiles are still on it
  });

  it("still has the room when the page is loaded again after its code was used", async () => {
    visiting = true;
    phoneStatus = 401;
    guestRooms = [theirRoom];
    open();
    await userEvent.click(await screen.findByRole("button", { name: "Continue with your room" }));
    await inTheRoom();
  });

  it("goes back to the tiles when the code was used and there is no room", async () => {
    visiting = true;
    phoneStatus = 401;
    open();
    await screen.findByText("This code has ended");
    await userEvent.click(await screen.findByRole("button", { name: "Back to the tiles" }));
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
