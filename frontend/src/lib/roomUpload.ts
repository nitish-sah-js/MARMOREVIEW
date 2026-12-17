/**
 * Uploading a room photo.
 *
 * Both upload paths (the room view and the manual editor) go through here,
 * so a room always gets the same camera model: the browser shrinks the photo
 * to the server's 1600 px cap - which the server would do anyway - and the
 * first 64 KB of the original along with it.
 *
 * The EXIF block sits at the very start of a JPEG (byte 20 in a normal file),
 * so those 64 KB still carry the photo's focal length. The browser's re-encode
 * drops it, and without it the server has to guess the focal length itself.
 *
 * The server scans one room at a time. Every upload carries a ticket the browser makes
 * up, and while it waits the server can be asked how many rooms are ahead of it.
 */
import { downscaleImage } from "./image";

/** How much of the original is sent along for its EXIF block. */
export const EXIF_HEAD_BYTES = 64 * 1024;

/** How often a waiting upload asks for its place in the line. */
export const QUEUE_ASK_MS = 1500;

/** A ticket for one upload: 32 characters of the kind the server takes (letters and digits). */
export function newTicket(): string {
  const bytes = new Uint8Array(16);
  if (globalThis.crypto?.getRandomValues) globalThis.crypto.getRandomValues(bytes);
  else for (let i = 0; i < bytes.length; i++) bytes[i] = Math.floor(Math.random() * 256);
  return Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
}

/** What the scanning overlay says of the line: nothing when it is this upload's turn
 *  (or the server said nothing). */
export function aheadWords(ahead: number | null | undefined): string | null {
  if (!ahead || ahead < 1) return null;
  return `${ahead} room${ahead === 1 ? "" : "s"} ahead of yours`;
}

/**
 * The photo to upload, shrunk, the form that carries it, and the upload's ticket.
 *
 * The shrunk photo is returned too: the customer sees it on screen while the
 * server scans, and it is what the result is shown at.
 */
export async function prepareRoomUpload(file: File): Promise<{ blob: Blob; form: FormData; ticket: string }> {
  const blob = await downscaleImage(file);
  const ticket = newTicket();
  const form = new FormData();
  form.append("image", blob, "room.jpg");
  form.append("exif_head", file.slice(0, EXIF_HEAD_BYTES), "head.jpg");
  form.append("ticket", ticket);
  return { blob, form, ticket };
}
