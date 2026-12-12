/** The caller's own catalogue and the seller's own library (nobody else sees either). */
import { call, callBlob, json, photoForm, put } from "./client";
import type { Corners, Marble, SavedTile, ShopEvent, TileDetails, TileFind } from "./types";

export const catalogue = {
  listMarbles: () => call<Marble[]>("/api/marbles"),
  /** One product, by its id. */
  getMarble: (id: string) => call<Marble>(`/api/marbles/${id}`),
  /** A product of the caller's own catalogue (a signed-in seller), or a customer's own tile. */
  createMarble: (form: FormData) => call<Marble>("/api/marbles", { method: "POST", body: form }),
  /** Change a product of the caller's own catalogue. */
  updateMarble: (id: string, p: TileDetails) => call<Marble>(`/api/marbles/${id}`, put(p)),
  /** A better photo for a product (with `corners`, the tile in it cut out and straightened). */
  replaceMarblePhoto: (id: string, file: File, corners?: Corners | null) =>
    call<Marble>(`/api/marbles/${id}/photo`, { method: "POST", body: photoForm(file, corners) }),
  deleteMarble: (id: string) => call(`/api/marbles/${id}`, { method: "DELETE" }),

  // ---- the seller's own library (nobody else sees it)
  listSavedTiles: () => call<SavedTile[]>("/api/seller/tiles"),
  createSavedTile: (form: FormData) => call<SavedTile>("/api/seller/tiles", { method: "POST", body: form }),
  updateSavedTile: (id: string, p: TileDetails) => call<SavedTile>(`/api/seller/tiles/${id}`, put(p)),
  /** A better photo for a saved tile (with `corners`, the tile in it cut out and straightened). */
  replaceSavedTilePhoto: (id: string, file: File, corners?: Corners | null) =>
    call<SavedTile>(`/api/seller/tiles/${id}/photo`, { method: "POST", body: photoForm(file, corners) }),
  deleteSavedTile: (id: string) => call(`/api/seller/tiles/${id}`, { method: "DELETE" }),
  /** Put a saved tile into the caller's own catalogue (its own copy of the photo). */
  publishSavedTile: (id: string, p: TileDetails) => call<Marble>(`/api/seller/tiles/${id}/publish`, json(p)),
  /** What the caller changed on their own photos (newest first). */
  listSellerHistory: () => call<ShopEvent[]>("/api/seller/history"),
  /** Remove a line of the history (the caller's own; the admin: anybody's). */
  deleteHistory: (id: string) => call(`/api/seller/history/${id}`, { method: "DELETE" }),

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
