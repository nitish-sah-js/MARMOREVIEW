/**
 * "Send to customer": the seller makes a share of the room on screen and hands the link
 * on (the share sheet, else the clipboard, else shown as text). A visitor has nothing to
 * share. The requests and the browser's share / clipboard are the only things mocked.
 */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AuthProvider } from "../auth";
import { ShareButton } from "../components/ShareButton";
import { parseRoomLink, type StoredLayer } from "../lib/restore";

const ROOM = "aaaaaaaaaaaaaaaa";
const TOKEN = "Tok_en-0123456789abcdefghijklmnopqrstuvwxyz";
const look = { layout: "straight", grout_mm: 2, grout_color: "#d8d4cc", rotation_deg: 0 } as const;
const layers: StoredLayer[] = [
  { k: "floor", p: "f1", t: "all", l: look },
  { k: "wall", p: "w1", t: "wall-1", l: look },
];

const account = {
  id: "u1", email: "seller@example.com", role: "seller", display_name: "S", shop_name: "",
  is_active: true, created_at: "2026-01-01T00:00:00+00:00", last_login_at: null,
};

let signedIn = true;
let made: { url: string; body: unknown }[] = [];

const reply = (data: unknown, status = 200) =>
  ({ ok: status < 400, status, statusText: "OK", json: async () => data }) as unknown as Response;

beforeEach(() => {
  signedIn = true;
  made = [];
  vi.stubGlobal("fetch", vi.fn(async (input: string, init?: RequestInit) => {
    const url = String(input);
    if (url === "/api/auth/me") return signedIn ? reply(account) : reply({ detail: "sign in first" }, 401);
    if (url === `/api/rooms/${ROOM}/shares` && init?.method === "POST") {
      const body = JSON.parse(String(init.body));
      made.push({ url, body });
      return reply({ token: TOKEN, room_id: ROOM, marble_ids: body.marble_ids });
    }
    return reply({ detail: "not found" }, 404);
  }));
});

afterEach(() => {
  vi.unstubAllGlobals();
  Reflect.deleteProperty(navigator, "share");
  Reflect.deleteProperty(navigator, "clipboard");
});

/** What the browser offers. A share sheet comes with a phone (a finger) unless `phone` says not. */
function browserCan({ share, clipboard, phone = !!share }: { share?: (d: ShareData) => Promise<void>; clipboard?: (t: string) => Promise<void>; phone?: boolean }) {
  vi.stubGlobal("matchMedia", (q: string) => ({ matches: phone && q.includes("coarse"), media: q, addEventListener() {}, removeEventListener() {} }));
  if (share) Object.defineProperty(navigator, "share", { value: share, configurable: true });
  Object.defineProperty(navigator, "clipboard", { value: clipboard ? { writeText: clipboard } : undefined, configurable: true });
}

async function press(skirting = true) {
  render(<AuthProvider><ShareButton roomId={ROOM} kind="wall" layers={layers} skirting={skirting} /></AuthProvider>);
  fireEvent.click(await screen.findByRole("button", { name: "Send to customer" }));
}

const shownLink = async () => ((await screen.findByLabelText("Share link")) as HTMLInputElement).value;

describe("the share button", () => {
  it("makes a share of the room's tiles and copies its link", async () => {
    const writeText = vi.fn(async () => undefined);
    browserCan({ clipboard: writeText });
    await press(false);
    expect(await screen.findByText("Link copied")).toBeInTheDocument();
    expect(made).toEqual([{ url: `/api/rooms/${ROOM}/shares`, body: { marble_ids: ["f1", "w1"] } }]);
    const link = await shownLink();
    expect(writeText).toHaveBeenCalledWith(link);
    // the room link of the room on screen, with the token: it opens that room as it is
    const parsed = parseRoomLink(link.slice(link.indexOf("#")));
    expect(parsed).toEqual({ id: ROOM, kind: "wall", layers, skirting: false, share: TOKEN });
    expect(link.startsWith(window.location.origin)).toBe(true);
  });

  it("hands the link to the phone's share sheet where there is one", async () => {
    const share = vi.fn(async (_d: ShareData) => undefined);
    browserCan({ share, clipboard: vi.fn(async () => undefined) });
    await press();
    expect(await screen.findByText("Link shared")).toBeInTheDocument();
    expect(share).toHaveBeenCalledTimes(1);
    expect(share.mock.calls[0][0].url).toBe(await shownLink());
  });

  it("shows the link to copy by hand when the browser can do neither", async () => {
    browserCan({});
    await press();
    expect(await screen.findByText(/Copy this link/)).toBeInTheDocument();
    expect(await shownLink()).toContain(`share=${TOKEN}`);
    expect(screen.queryByText("Link copied")).toBeNull();
  });

  it("shows the link when the share sheet is closed without sharing", async () => {
    const share = vi.fn(async () => {
      throw Object.assign(new Error("closed"), { name: "AbortError" });
    });
    browserCan({ share });
    await press();
    expect(await screen.findByText(/Copy this link/)).toBeInTheDocument();
  });

  it("makes one share for one room and its tiles, however often it is pressed", async () => {
    browserCan({ clipboard: vi.fn(async () => undefined) });
    await press();
    await screen.findByText("Link copied");
    fireEvent.click(screen.getByRole("button", { name: "Send to customer" }));
    await waitFor(() => expect(screen.getByText("Link copied")).toBeInTheDocument());
    await new Promise((r) => setTimeout(r, 20));
    expect(made).toHaveLength(1);
  });

  it("uses the clipboard on a computer, even where the browser has a share sheet", async () => {
    const share = vi.fn(async (_d: ShareData) => undefined);
    const writeText = vi.fn(async () => undefined);
    browserCan({ share, clipboard: writeText, phone: false });
    await press();
    expect(await screen.findByText("Link copied")).toBeInTheDocument();
    expect(share).not.toHaveBeenCalled();
  });

  it("frees the button and shows the link while a share sheet never answers", async () => {
    browserCan({ share: () => new Promise<void>(() => {}) });
    await press();
    expect(await shownLink()).toContain(`share=${TOKEN}`);
    await waitFor(() => expect(screen.getByRole("button", { name: "Send to customer" })).not.toBeDisabled());
  });

  it("is not there for a visitor", async () => {
    signedIn = false;
    render(<AuthProvider><ShareButton roomId={ROOM} kind="wall" layers={layers} skirting /></AuthProvider>);
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByRole("button", { name: "Send to customer" })).toBeNull();
  });
});
