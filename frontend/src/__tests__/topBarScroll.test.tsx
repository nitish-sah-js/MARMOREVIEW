/** The top bar goes away when the page is scrolled down and comes back when it is scrolled up. */
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AuthProvider } from "../auth";
import { TopBar } from "../components/TopBar";

const user = { email: "ana@example.com", role: "seller", display_name: "Ana", shop_name: "Ana Tiles" };

/** Scroll the page to `y`, and let the frame the bar answers in go by. */
async function scrollTo(y: number) {
  Object.defineProperty(window, "scrollY", { value: y, configurable: true });
  act(() => {
    window.dispatchEvent(new Event("scroll"));
  });
  await new Promise((r) => setTimeout(r, 40));
}

beforeEach(async () => {
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: false, status: 401, statusText: "x", json: async () => ({}) }) as unknown as Response));
  await scrollTo(0);
  render(
    <AuthProvider>
      <TopBar page="customer" user={user} />
    </AuthProvider>,
  );
});

afterEach(async () => {
  vi.unstubAllGlobals();
  await scrollTo(0);
});

const bar = () => screen.getByRole("banner");

describe("the top bar on scroll", () => {
  it("is shown at the top of the page", () => {
    expect(bar()).not.toHaveClass("is-hidden");
  });

  it("goes away scrolling down and comes back scrolling up", async () => {
    await scrollTo(300);
    await waitFor(() => expect(bar()).toHaveClass("is-hidden"));
    await scrollTo(500);
    await waitFor(() => expect(bar()).toHaveClass("is-hidden"));
    await scrollTo(450); // a little way up: back at once
    await waitFor(() => expect(bar()).not.toHaveClass("is-hidden"));
    await scrollTo(700);
    await waitFor(() => expect(bar()).toHaveClass("is-hidden"));
  });

  it("ignores a tiny move, and is always back at the very top", async () => {
    await scrollTo(300);
    await waitFor(() => expect(bar()).toHaveClass("is-hidden"));
    await scrollTo(297); // 3 px: a finger's jitter
    expect(bar()).toHaveClass("is-hidden");
    await scrollTo(0);
    await waitFor(() => expect(bar()).not.toHaveClass("is-hidden"));
  });

  it("comes back when something in it gets the focus (the keyboard)", async () => {
    await scrollTo(300);
    await waitFor(() => expect(bar()).toHaveClass("is-hidden"));
    await userEvent.tab(); // the logo link
    await waitFor(() => expect(bar()).not.toHaveClass("is-hidden"));
  });
});
