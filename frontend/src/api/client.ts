/**
 * How every request is made, and what a failed one says.
 *
 * One function sends them all (`call`), so three things are the same wherever a
 * request is made from: the cookies travel with it, a failure reads as a sentence, and
 * a session the server no longer knows signs the person out of the page.
 */
import type { Corners } from "./types";

/** A failed request; `status` is the HTTP status (401 = not signed in, 403 = not
 *  allowed, 0 = the server was not reached at all). */
export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

/** What a request that never got an answer says (the browser's own words differ by browser). */
const UNREACHABLE = "Cannot reach the server.";

let onUnauthorized: (() => void) | null = null;

/**
 * What to do when a call that needs an account answers 401: the session ended on the
 * server (it expired, or the password was changed elsewhere), and the page must stop
 * showing the account as signed in.
 */
export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorized = handler;
}

/**
 * Whether a 401 from this call means "the session is gone". Not for the sign-in calls
 * themselves, where a 401 is an ordinary answer: nobody is signed in (`GET /api/auth/me`
 * at the start), the email or the password is wrong, the *current* password is wrong.
 * Saving the profile (`PATCH /api/auth/me`) is under `/api/auth/` too, but it needs an
 * account like any other call.
 */
function sessionEnded(url: string, method: string): boolean {
  if (!url.startsWith("/api/auth/")) return true;
  return url === "/api/auth/me" && method === "PATCH";
}

/**
 * Every request carries the cookies (the signed-in session and the customer's
 * own session), so the browser tells the server who is asking.
 */
export async function call<T>(url: string, init?: RequestInit): Promise<T> {
  return (await send(url, init)).json();
}

/** A request whose answer is a file (an image), with the same cookies and the same failures as `call`. */
export async function callBlob(url: string, init?: RequestInit): Promise<Blob> {
  return (await send(url, init)).blob();
}

/** One request: the answer if it is a success, else an ApiError that reads as a sentence. */
async function send(url: string, init?: RequestInit): Promise<Response> {
  let r: Response;
  try {
    r = await fetch(url, { credentials: "include", ...init });
  } catch {
    throw new ApiError(UNREACHABLE, 0);
  }
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try {
      const body = await r.json();
      msg = detailMessage(body?.detail) ?? msg;
    } catch {
      /* keep status text */
    }
    if (r.status === 401 && sessionEnded(url, init?.method ?? "GET")) onUnauthorized?.();
    throw new ApiError(msg, r.status);
  }
  return r;
}

/**
 * What the server said went wrong, as a sentence a person can read: its own sentence
 * where it sent one, and "field: reason" for each value it refused (a 422 lists them
 * as `{loc, msg}`; shown raw, the seller read a block of JSON). Null when the answer
 * holds neither: the caller keeps the status line.
 */
export function detailMessage(detail: unknown): string | null {
  if (typeof detail === "string") return detail;
  if (!Array.isArray(detail)) return null;
  const lines: string[] = [];
  for (const item of detail) {
    if (!item || typeof item !== "object") continue;
    const { loc, msg } = item as { loc?: unknown; msg?: unknown };
    if (typeof msg !== "string") continue;
    const field = Array.isArray(loc) && loc.length ? loc[loc.length - 1] : null;
    // "body" alone is the whole request, not a field worth naming
    lines.push(field !== null && field !== "body" ? `${String(field)}: ${msg}` : msg);
  }
  return lines.length ? lines.join("; ") : null;
}

const body = (method: string) => (data: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(data),
});

/** A JSON body sent with POST. */
export const json = body("POST");
/** A whole row replaced: PUT. */
export const put = body("PUT");
/** A change to part of a row: the routes that take one answer to PATCH, and a PUT there is a 405. */
export const patch = body("PATCH");

/** A photo, as the upload routes take it; with `corners`, the tile in it is cut out and straightened. */
export function photoForm(file: Blob, corners?: Corners | null): FormData {
  const form = new FormData();
  if (file instanceof File) form.append("image", file);
  else form.append("image", file, "tile.jpg");
  if (corners) form.append("corners", JSON.stringify(corners));
  return form;
}

/** The admin's lists, narrowed to one seller. */
export function sellerQuery(sellerId?: string): string {
  return sellerId ? `?seller_id=${encodeURIComponent(sellerId)}` : "";
}
