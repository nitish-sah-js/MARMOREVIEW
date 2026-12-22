/**
 * A room photo from the phone to the computer: the link in the QR, and the photo as the
 * phone sends it.
 *
 * The code travels in the address's hash, which a browser sends to no server.
 */
import { SERVER_READS, shrinkForUpload } from "./image";

/** How often the computer asks whether the photo is there. */
export const PHONE_ASK_MS = 2000;
/** How long the computer waits before it asks for a code again when it could not get one. */
export const PHONE_RETRY_MS = 10_000;
/** How long the phone waits for its room before it offers the tiles meanwhile. */
export const PHONE_SLOW_MS = 90_000;
/** The largest photo the server takes (`phone_upload.MAX_PHOTO_BYTES`). */
export const PHONE_MAX_BYTES = 25 * 1024 * 1024;

const LOCAL_HOSTS = new Set(["localhost", "127.0.0.1", "[::1]"]);

/**
 * The link the phone opens: the computer's own address, or the one the server was told
 * (`MARBLE_PUBLIC_URL`) when the computer is the server itself. Null: `localhost` on a
 * phone is the phone, so there is no link to give.
 */
export function phoneLink(code: string, publicUrl: string | null, at: { origin: string; hostname: string }): string | null {
  const base = LOCAL_HOSTS.has(at.hostname) ? publicUrl : at.origin;
  return base ? `${base}/#phone=${code}` : null;
}

/** The code in a phone link; "" for one with a broken code, null for any other address. */
export function parsePhoneLink(hash: string): string | null {
  if (!hash.startsWith("#phone=")) return null;
  const code = hash.slice("#phone=".length);
  return /^[A-Za-z0-9_-]{16,128}$/.test(code) ? code : "";
}

/**
 * The photo as it is sent. The original where the computer can open it: its EXIF block has
 * the focal length, which sizes the room. Anything else (HEIC, a huge file) as a JPEG copy.
 */
export async function photoForComputer(file: File): Promise<File> {
  if (SERVER_READS.has(file.type) && file.size <= PHONE_MAX_BYTES) return file;
  return shrinkForUpload(file);
}
