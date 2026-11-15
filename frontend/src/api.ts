export type Finish = "polished" | "honed" | "matte";
/** The kinds of surface a product can be offered for (and the catalogue's tabs). */
export type Kind = "floor" | "wall" | "countertop";
/** What the API accepts for a surface: the same three kinds. */
export type Surface = Kind;
export type Layout = "straight" | "staggered" | "continuous";
export type Pt = [number, number];

/** How a tile is laid: pattern, direction and joint. */
export interface Look {
  layout: Layout;
  grout_mm: number;
  grout_color: string;
  rotation_deg: number;
}

export interface Marble {
  id: string;
  name: string;
  width_mm: number;
  height_mm: number;
  finish: Finish;
  image_url: string;
  surfaces: Surface[];
  source: "shop" | "customer";
  /** the slab's edge (countertops): how thick it is, how far it reaches over its base */
  thickness_mm: number;
  overhang_mm: number;
  edge_profile: EdgeProfile;
  /** the photo's own resolution in pixels per millimetre (too low: the tile cannot show its pattern) */
  source_px_per_mm: number | null;
}

/** How a slab's corner is finished. */
export type EdgeProfile = "square" | "eased";

/** What a tile's details are set to (the surfaces as the API takes them: a comma list). */
export interface TileDetails {
  name?: string;
  width_mm?: number;
  height_mm?: number;
  finish?: Finish;
  surfaces?: string;
  thickness_mm?: number;
  overhang_mm?: number;
  edge_profile?: EdgeProfile;
}

/** A tile the shop keeps for itself: its photo and its details, not published to
 * the customers until the shop puts it in the catalogue. */
export interface SavedTile {
  id: string;
  name: string;
  width_mm: number;
  height_mm: number;
  finish: Finish;
  image_url: string;
  surfaces: Surface[];
  thickness_mm: number;
  overhang_mm: number;
  edge_profile: EdgeProfile;
}

/** A line of the shop's history: what it changed on its photos. */
export interface ShopEvent {
  id: string;
  at: string;
  kind:
    | "tile_saved"
    | "tile_edited"
    | "tile_photo"
    | "tile_published"
    | "tile_forgotten"
    | "product_edited"
    | "product_photo"
    | "product_deleted";
  what: string;
  tile_id: string | null;
  image_url: string | null;
  details: Record<string, unknown>;
}

/** A kind a scanned surface can have: the three kinds plus a countertop's front edge. */
export type ScanKind = Kind | "counter_edge";

export interface ScanSurface {
  id: string;
  kind: ScanKind;
  label: string;
  quad: Pt[];
  width_mm: number;
  height_mm: number;
  offset_mm: Pt;
  /** split lines [x1, y1, x2, y2] (image px), each cutting across the whole surface */
  splits: [number, number, number, number][];
  /** tile of each part (key: one "+"/"-" per line) or null for no tile; unlisted parts take the layer's */
  parts: Record<string, string | null>;
}

export interface Scan {
  status: "ok" | "unavailable";
  surfaces: ScanSurface[];
}

export interface Room {
  id: string;
  image_url: string;
  width: number;
  height: number;
  scan: Scan;
}

export interface ComposeLayer {
  surface_ids: string[];
  marble_id: string;
  layout: Layout;
  grout_mm: number;
  grout_color: string;
  rotation_deg: number;
}

export interface AddSurfaceParams {
  kind: Surface;
  mask_id: string;
  quad: Pt[];
  quad_width_mm: number;
  quad_height_mm?: number;
  replaces?: string;
}

export interface Segmentation {
  mask_id: string;
  overlay: string;
  segmenter: string;
  quad: Pt[];
  quad_width_mm: number;
  quad_height_mm: number;
  /** points = measured 3D (AI), vanishing = from straight lines, fallback = rough guess,
   *  manual = a surface the user already aligned by hand */
  geometry_source: "points" | "vanishing" | "fallback" | "manual";
  focal_px: number;
}

/** Loop edits of a selection: redraw it, add to it, cut from it. */
export type LoopMode = "redraw" | "add" | "cut";

export interface LoopParams {
  polygon: Pt[];
  mode: LoopMode;
  /** the selection the loop edits (add / cut need one) */
  base_mask_id?: string;
  surface: Surface;
  /** false: use the shape exactly as drawn (manual correction, no model) */
  snap?: boolean;
}

export interface RenderParams {
  room_id: string;
  mask_id: string;
  marble_id: string;
  quad: Pt[];
  quad_width_mm: number;
  quad_height_mm?: number;
  layout: Layout;
  grout_mm: number;
  grout_color: string;
  rotation_deg: number;
  /** the surface that was drawn: a countertop gets its slab's face below the front edge */
  surface?: Surface;
}

/** A failed request; `status` is the HTTP status (403 = shop key missing or wrong). */
export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

async function call<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, init);
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try {
      const body = await r.json();
      msg = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* keep status text */
    }
    throw new ApiError(msg, r.status);
  }
  return r.json();
}

const SHOP_KEY = "mv-shop-key";

/** The shop key kept in this browser ("" if none or storage is unavailable). */
export function shopKey(): string {
  try {
    return localStorage.getItem(SHOP_KEY) ?? "";
  } catch {
    return "";
  }
}

export function setShopKey(key: string): void {
  try {
    localStorage.setItem(SHOP_KEY, key);
  } catch {
    /* not kept: asked again next visit */
  }
}

const shopHeaders = (): Record<string, string> => {
  const key = shopKey();
  return key ? { "X-Shop-Key": key } : {};
};

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

export const api = {
  listMarbles: (sessionId: string) =>
    call<Marble[]>(`/api/marbles?session_id=${encodeURIComponent(sessionId)}`),
  /** One product, by its id. */
  getMarble: (id: string) => call<Marble>(`/api/marbles/${id}`),
  /** A customer's own tile (form has source=customer and session_id). */
  createMarble: (form: FormData) => call<Marble>("/api/marbles", { method: "POST", body: form }),
  // Shop only: these send the shop key.
  listAllMarbles: () => call<Marble[]>("/api/marbles?all=true", { headers: shopHeaders() }),
  createShopMarble: (form: FormData) =>
    call<Marble>("/api/marbles", { method: "POST", body: form, headers: shopHeaders() }),
  /** Change a product in the catalogue (the shop's own products). */
  updateShopMarble: (id: string, p: TileDetails) =>
    call<Marble>(`/api/marbles/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(p),
    }),
  /** A better photo for a product in the catalogue. */
  replaceShopMarblePhoto: (id: string, file: File) => {
    const form = new FormData();
    form.append("image", file);
    return call<Marble>(`/api/marbles/${id}/photo`, {
      method: "POST",
      body: form,
      headers: shopHeaders(),
    });
  },
  deleteMarble: (id: string) => call(`/api/marbles/${id}`, { method: "DELETE", headers: shopHeaders() }),
  // Shop only: the shop's own tiles, kept out of the customers' catalogue.
  listSavedTiles: () => call<SavedTile[]>("/api/shop/tiles", { headers: shopHeaders() }),
  createSavedTile: (form: FormData) =>
    call<SavedTile>("/api/shop/tiles", { method: "POST", body: form, headers: shopHeaders() }),
  updateSavedTile: (id: string, p: TileDetails) =>
    call<SavedTile>(`/api/shop/tiles/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(p),
    }),
  /** A better photo for a saved tile. */
  replaceSavedTilePhoto: (id: string, file: File) => {
    const form = new FormData();
    form.append("image", file);
    return call<SavedTile>(`/api/shop/tiles/${id}/photo`, {
      method: "POST",
      body: form,
      headers: shopHeaders(),
    });
  },
  deleteSavedTile: (id: string) => call(`/api/shop/tiles/${id}`, { method: "DELETE", headers: shopHeaders() }),
  /** Put a saved tile into the customers' catalogue (its own copy of the photo). */
  publishSavedTile: (id: string, p: TileDetails) =>
    call<Marble>(`/api/shop/tiles/${id}/publish`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(p),
    }),
  /** What the shop changed on its photos (newest first). */
  listShopHistory: () => call<ShopEvent[]>("/api/shop/history", { headers: shopHeaders() }),
  createRoom: (form: FormData) => call<Room>("/api/rooms", { method: "POST", body: form }),
  /** A room with its current scan (reopened from its link). */
  getRoom: (roomId: string) => call<Room>(`/api/rooms/${roomId}`),
  addSurface: (roomId: string, p: AddSurfaceParams) =>
    call<Scan>(`/api/rooms/${roomId}/scan/surfaces`, json(p)),
  saveSplits: (roomId: string, surfaceId: string, lines: [number, number, number, number][], parts: Record<string, string | null>) =>
    call<Scan>(`/api/rooms/${roomId}/scan/surfaces/${encodeURIComponent(surfaceId)}/splits`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ lines, parts }),
    }),
  compose: (roomId: string, layers: ComposeLayer[]) =>
    call<{ image_url: string }>(`/api/rooms/${roomId}/compose`, json({ layers })),
  segment: (roomId: string, points: Pt[], labels: number[], surface: Surface) =>
    call<Segmentation>(`/api/rooms/${roomId}/segment`, json({ points, labels, surface })),
  /** A rough loop; the model draws the exact outline inside it. */
  segmentLoop: (roomId: string, p: LoopParams) => call<Segmentation>(`/api/rooms/${roomId}/segment/loop`, json(p)),
  /** The Edge tool: the selection's edge along a straight line [x1, y1, x2, y2] made straight. */
  segmentEdge: (roomId: string, p: { line: [number, number, number, number]; base_mask_id: string; surface: Surface }) =>
    call<Segmentation>(`/api/rooms/${roomId}/segment/edge`, json(p)),
  /** A scanned surface as an editable selection (the start of "Fix a surface"). */
  surfaceSelection: (roomId: string, surfaceId: string) =>
    call<Segmentation>(`/api/rooms/${roomId}/scan/surfaces/${encodeURIComponent(surfaceId)}/selection`, json({})),
  render: (p: RenderParams) =>
    call<{ image_url: string; quad_height_mm: number }>("/api/render", json(p)),
};
