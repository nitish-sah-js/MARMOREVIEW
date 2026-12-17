/** The caller's own catalogue (nobody else sees it), and the tile scan. */
import { call, callBlob, photoForm, put } from "./client";
import type { Corners, Marble, TileDetails, TileFind } from "./types";

export const catalogue = {
  listMarbles: () => call<Marble[]>("/api/marbles"),
  /** One product, by its id. */
  getMarble: (id: string) => call<Marble>(`/api/marbles/${id}`),
  /** A new product in the caller's own catalogue. */
  createMarble: (form: FormData) => call<Marble>("/api/marbles", { method: "POST", body: form }),
  /** Change a product of the caller's own catalogue. */
  updateMarble: (id: string, p: TileDetails) => call<Marble>(`/api/marbles/${id}`, put(p)),
  /** A better photo for a product (with `corners`, the tile in it cut out and straightened). */
  replaceMarblePhoto: (id: string, file: File, corners?: Corners | null) =>
    call<Marble>(`/api/marbles/${id}/photo`, { method: "POST", body: photoForm(file, corners) }),
  deleteMarble: (id: string) => call(`/api/marbles/${id}`, { method: "DELETE" }),

  // ---- the tile scan (nothing is stored until the photo is uploaded with its corners)
  /** Where the tile is in a photo (a small copy is enough). */
  detectTile: (photo: Blob) =>
    call<TileFind>("/api/seller/tile-scan/detect", { method: "POST", body: photoForm(photo) }),
  /** The tile as it would be stored, small. */
  previewTile: (photo: Blob, corners: Corners, aspect: number) => {
    const form = photoForm(photo, corners);
    form.append("aspect", String(aspect));
    return callBlob("/api/seller/tile-scan/preview", { method: "POST", body: form });
  },
};
