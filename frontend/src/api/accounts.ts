/** The accounts: who is signed in, signing in and out, the profile. */
import { call, json, patch } from "./client";
import type { User } from "./types";

export const accounts = {
  /** The signed-in account (401 when nobody is signed in). */
  me: () => call<User>("/api/auth/me"),
  signup: (body: { email: string; password: string; display_name?: string; shop_name?: string; phone?: string; phone_is_whatsapp?: boolean }) =>
    call<User>("/api/auth/signup", json(body)),
  login: (body: { email: string; password: string }) =>
    call<User>("/api/auth/login", json(body)),
  logout: () => call<{ ok: boolean }>("/api/auth/logout", { method: "POST" }),
  updateProfile: (body: { display_name?: string; shop_name?: string }) =>
    call<User>("/api/auth/me", patch(body)),
  changePassword: (body: { current_password: string; new_password: string }) =>
    call<{ ok: boolean }>("/api/auth/me/password", json(body)),
};
