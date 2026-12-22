/**
 * How every request is made, and what a failed one says.
 *
 * One function sends them all (`call`), so three things are the same wherever a
 * request is made from: the cookies travel with it, a failure reads as a sentence, and
 * a session the server no longer knows signs the person out of the page.
 */
import type { Corners } from "./types";

/** A failed request; `status` is the HTTP status (401 = not signed in, 403 = not
 *  allowed, 0 = no answer: the server was not reached, or it did not answer in time). */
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
 * account like any other call. The phone's calls carry a QR's code, not a session: a 401
 * there says the code has ended, and a phone that is signed in stays signed in.
 */
function sessionEnded(url: string, method: string): boolean {
  if (["/api/phone-upload/opened", "/api/phone-upload/photo", "/api/guest/room"].includes(url)) return false;
  if (!url.startsWith("/api/auth/")) return true;
  return url === "/api/auth/me" && method === "PATCH";
}

/** How long an ordinary request may take before the page stops waiting (a compose can take ~20 s). */
export const CALL_TIMEOUT_MS = 60_000;
/**
 * How long a request that uploads a file may take: a photo over mobile data, and a room's upload
 * runs the depth, the scan and the lighting in the same request (12-30 s on the server alone).
 */
export const UPLOAD_TIMEOUT_MS = 180_000;

/** What a request that took too long says. */
export const SLOW_UPLOAD = "The connection is slow, the upload did not finish. Try again.";
export const SLOW_ANSWER = "The connection is slow, the server did not answer in time. Try again.";

/** A request's options, and how long it may take (left out: by what it sends, see `timeoutFor`). */
export interface CallInit extends RequestInit {
  timeoutMs?: number;
}

/** Whether a request sends a file: in a form, or as the body itself. */
const isUpload = (init: RequestInit | undefined) => init?.body instanceof FormData || init?.body instanceof Blob;

/** An upload gets the long wait; everything else the ordinary one. */
function timeoutFor(init: RequestInit | undefined): number {
  return isUpload(init) ? UPLOAD_TIMEOUT_MS : CALL_TIMEOUT_MS;
}

/**
 * Every request carries the cookie of the signed-in session, so the browser tells the
 * server who is asking.
 */
export async function call<T>(url: string, init?: CallInit): Promise<T> {
  return request(url, init, (r) => r.json() as Promise<T>);
}

/** A request whose answer is a file (an image), with the same cookies and the same failures as `call`. */
export async function callBlob(url: string, init?: CallInit): Promise<Blob> {
  return request(url, init, (r) => r.blob());
}

/**
 * One request and the reading of its answer, given up after its time: a stalled upload on
 * mobile data would otherwise leave "Saving…" on screen for ever. The time covers the answer's
 * body too (a connection can stall halfway through it).
 */
async function request<T>(url: string, init: CallInit | undefined, read: (r: Response) => Promise<T>): Promise<T> {
  const { timeoutMs, ...rest } = init ?? {};
  const limit = timeoutMs ?? timeoutFor(rest);
  const slow = isUpload(rest) ? SLOW_UPLOAD : SLOW_ANSWER;
  const controller = new AbortController();
  const outer = rest.signal;
  // the caller's own signal still cancels the request
  const forward = () => controller.abort();
  if (outer?.aborted) controller.abort();
  else outer?.addEventListener("abort", forward, { once: true });
  let timer: ReturnType<typeof setTimeout> | undefined;
  // raced rather than only aborted: the answer is given up even where the abort is not honoured
  const late = new Promise<never>((_, reject) => {
    timer = setTimeout(() => {
      reject(new ApiError(slow, 0)); // first, so the abort's own failure cannot win the race
      controller.abort();
    }, limit);
  });
  try {
    return await Promise.race([send(url, { ...rest, signal: controller.signal }, outer).then(read), late]);
  } finally {
    clearTimeout(timer);
    outer?.removeEventListener("abort", forward);
  }
}

/** One request: the answer if it is a success, else an ApiError that reads as a sentence. */
async function send(url: string, init: RequestInit, outer: AbortSignal | null | undefined): Promise<Response> {
  let r: Response;
  try {
    r = await fetch(url, { credentials: "include", ...init });
  } catch (e) {
    if (outer?.aborted) throw e; // the caller cancelled it: not a failure to report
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
    if (r.status === 401 && sessionEnded(url, init.method ?? "GET")) onUnauthorized?.();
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
