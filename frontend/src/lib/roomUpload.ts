/**
 * Uploading a room photo.
 *
 * Both upload paths (the customer flow and the manual editor) go through here,
 * so a room always gets the same camera model: the browser shrinks the photo
 * to the server's 1600 px cap - which the server would do anyway - and the
 * first 64 KB of the original along with it.
 *
 * The EXIF block sits at the very start of a JPEG (byte 20 in a normal file),
 * so those 64 KB still carry the photo's focal length. The browser's re-encode
 * drops it, and without it the server has to guess the focal length itself.
 */
import { downscaleImage } from "./image";

/** How much of the original is sent along for its EXIF block. */
export const EXIF_HEAD_BYTES = 64 * 1024;

/**
 * The photo to upload, shrunk, and the form that carries it.
 *
 * The shrunk photo is returned too: the customer sees it on screen while the
 * server scans, and it is what the result is shown at.
 */
export async function prepareRoomUpload(file: File): Promise<{ blob: Blob; form: FormData }> {
  const blob = await downscaleImage(file);
  const form = new FormData();
  form.append("image", blob, "room.jpg");
  form.append("exif_head", file.slice(0, EXIF_HEAD_BYTES), "head.jpg");
  return { blob, form };
}
