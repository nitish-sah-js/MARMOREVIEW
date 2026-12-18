/**
 * Two things every request must do the same way, wherever it is made from:
 * say one plain sentence when the server cannot be reached, and sign the person out
 * of the page when the server says their session is gone.
 *
 * The requests are the only thing mocked.
 */
import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { api, setUnauthorizedHandler, type User } from "../api";
import { AuthProvider, useAuth } from "../auth";

const seller: User = {
  id: "u1",
  email: "ana@example.com",
  role: "seller",
  display_name: "Ana",
  shop_name: "Stone",
  phone: "",
  phone_is_whatsapp: false,
  is_active: true,
  created_at: "2026-11-01T10:00:00",
  last_login_at: null,
};

const reply = (data: unknown, status = 200) =>
  ({ ok: status < 400, status, statusText: status === 401 ? "Unauthorized" : "OK", json: async () => data }) as unknown as Response;

afterEach(() => {
  vi.unstubAllGlobals();
  setUnauthorizedHandler(null);
});

describe("a server that cannot be reached", () => {
  it("is one plain sentence, whatever the browser's own words were", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("Failed to fetch");
      }),
    );
    await expect(api.listMarbles()).rejects.toMatchObject({ status: 0, message: "Cannot reach the server." });
  });
});

describe("a session the server no longer knows", () => {
  it("tells the page when a call that needs an account answers 401", async () => {
    const gone = vi.fn();
    setUnauthorizedHandler(gone);
    vi.stubGlobal("fetch", vi.fn(async () => reply({ detail: "sign in first" }, 401)));
    await expect(api.listMarbles()).rejects.toMatchObject({ status: 401 });
    expect(gone).toHaveBeenCalledTimes(1);
  });

  it("does not for the sign-in calls themselves: a wrong current password is a 401 too", async () => {
    const gone = vi.fn();
    setUnauthorizedHandler(gone);
    vi.stubGlobal("fetch", vi.fn(async () => reply({ detail: "the current password is wrong" }, 401)));
    await expect(api.changePassword({ current_password: "a", new_password: "b" })).rejects.toMatchObject({
      status: 401,
      message: "the current password is wrong",
    });
    await expect(api.login({ email: "a@example.com", password: "x" })).rejects.toMatchObject({ status: 401 });
    await expect(api.me()).rejects.toMatchObject({ status: 401 });
    expect(gone).not.toHaveBeenCalled();
  });

  it("does when the profile is saved with a session that has ended", async () => {
    // PATCH /api/auth/me is under /api/auth/, but it is a call that needs an account like
    // any other: its 401 can only mean the session is gone
    const gone = vi.fn();
    setUnauthorizedHandler(gone);
    vi.stubGlobal("fetch", vi.fn(async () => reply({ detail: "sign in first" }, 401)));
    await expect(api.updateProfile({ display_name: "A" })).rejects.toMatchObject({ status: 401 });
    expect(gone).toHaveBeenCalledTimes(1);
  });

  it("signs the person out of the page", async () => {
    let signedIn = true;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (url === "/api/auth/me") return signedIn ? reply(seller) : reply({ detail: "sign in first" }, 401);
        return reply({ detail: "sign in first" }, 401);
      }),
    );
    function Who() {
      const { user, loading } = useAuth();
      return <p>{loading ? "wait" : user ? user.email : "nobody"}</p>;
    }
    render(
      <AuthProvider>
        <Who />
      </AuthProvider>,
    );
    await screen.findByText("ana@example.com");
    // the session ends on the server; the next call that needs it finds out
    signedIn = false;
    await act(async () => {
      await api.listMarbles().catch(() => undefined);
    });
    await waitFor(() => expect(screen.getByText("nobody")).toBeInTheDocument());
  });
});
