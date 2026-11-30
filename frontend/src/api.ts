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
  source: "seller" | "customer";
  /** the seller it belongs to (null: a customer's own upload) */
  owner_id: string | null;
  /** the admin's view says whose it is */
  seller?: string;
  /** the slab's edge (countertops): how thick it is, how far it reaches over its base */
  thickness_mm: number;
  overhang_mm: number;
  edge_profile: EdgeProfile;
  /** the photo's own resolution in pixels per millimetre (too low: the tile cannot show its pattern) */
  source_px_per_mm: number | null;
}

/** How a slab's corner is finished. */
export type EdgeProfile = "square" | "eased" | "bevel" | "half_bullnose" | "full_bullnose";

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

/** A tile the seller keeps for itself: its photo and its details, not published to
 * the customers until the seller puts it in their own catalogue. */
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
  /** the seller it belongs to */
  owner_id: string | null;
  /** the admin's view says whose it is */
  seller?: string;
}

/** A line of a seller's history: what it changed on its photos. */
export interface ShopEvent {
  id: string;
  at: string;
  kind:
    | "tile_saved"
    | "tile_edited"
    | "tile_photo"
    | "tile_published"
    | "tile_forgotten"
    | "product_added"
    | "product_edited"
    | "product_photo"
    | "product_deleted";
  what: string;
  tile_id: string | null;
  image_url: string | null;
  details: Record<string, unknown>;
  owner_id?: string | null;
  /** the admin's view says whose it is */
  seller?: string;
}

/** What the training corpus holds (the admin's overview). */
export interface TrainingSummary {
  sellers: { seller_id: string; products: number; photos: number; edits: number }[];
  products: number;
  photos: number;
  edits: number;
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
  /** the clad object ("box-1") this surface is a face of; null for the rest */
  group: string | null;
}

export interface Scan {
  status: "ok" | "unavailable";
  surfaces: ScanSurface[];
  /** after a save asked to clad an object: how many faces it became, and why only one */
  clad?: { group?: string; faces: number; reason?: "one_plane" | "no_depth" };
}

export interface Room {
  id: string;
  image_url: string;
  width: number;
  height: number;
  scan: Scan;
}

export interface EdgeSettings {
  thickness_mm: number;
  overhang_mm: number;
  edge_profile: EdgeProfile;
}

export interface ComposeLayer {
  surface_ids: string[];
  marble_id: string;
  layout: Layout;
  grout_mm: number;
  grout_color: string;
  rotation_deg: number;
  /** Room-preview overrides for a countertop slab; the product remains the default. */
  thickness_mm?: number;
  overhang_mm?: number;
  edge_profile?: EdgeProfile;
}

export interface AddSurfaceParams {
  kind: Surface;
  mask_id: string;
  quad: Pt[];
  quad_width_mm: number;
  quad_height_mm?: number;
  replaces?: string;
  /** "This is a box or pillar": save one surface per face of the selected object (walls only) */
  clad?: boolean;
  /** the customer typed or measured the width: it sets the scale of the whole room */
  width_set?: boolean;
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
  /** the customer typed or measured the width (else the room's own size for the quad is drawn) */
  width_set?: boolean;
}

/** A failed request; `status` is the HTTP status (401 = not signed in, 403 = not allowed). */
export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

/**
 * Every request carries the cookies (the signed-in session and the customer's
 * own session), so the browser tells the server who is asking.
 */
async function call<T>(url: string, init?: RequestInit): Promise<T> {
  const r = await fetch(url, { credentials: "include", ...init });
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try {
      const body = await r.json();
      msg = detailMessage(body?.detail) ?? msg;
    } catch {
      /* keep status text */
    }
    throw new ApiError(msg, r.status);
  }
  return r.json();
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

const json = (body: unknown): RequestInit => ({
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

const put = (body: unknown): RequestInit => ({
  method: "PUT",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

/** A change to part of a row: the routes that take one answer to PATCH, and a PUT there is a 405. */
const patch = (body: unknown): RequestInit => ({
  method: "PATCH",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

/** An account: a seller, or the admin. */
export interface User {
  id: string;
  email: string;
  role: "admin" | "seller";
  display_name: string;
  shop_name: string;
  is_active: boolean;
  created_at: string;
  last_login_at: string | null;
}

/** A room's place in the real-room benchmark (the admin's). */
export interface BenchmarkStatus {
  in_benchmark: boolean;
  frozen_at: string | null;
  /** Surfaces fixed by hand when it was saved. */
  hand_surfaces: number | null;
  /** Rooms in the benchmark. */
  rooms: number;
  /** The room was fixed again after it was saved (the saved copy is older). */
  changed_since: boolean;
}

/** A room, as the admin's list shows it. */
export interface AdminRoom {
  id: string;
  image_url: string;
  width: number;
  height: number;
  created_at: string;
  scan_status: string;
  surfaces: number;
  /** Surfaces someone fixed by hand ("Fix a surface"). */
  hand_surfaces: number;
  /** Fixes in the training log. */
  fixes: number;
  in_benchmark: boolean;
  changed_since: boolean;
}

/** A seller, as the admin sees them. */
export interface Seller extends User {
  products: number;
  tiles: number;
}

export const api = {
  // ---- the accounts
  /** The signed-in account (401 when nobody is signed in). */
  me: () => call<User>("/api/auth/me"),
  signup: (body: { email: string; password: string; display_name?: string; shop_name?: string }) =>
    call<User>("/api/auth/signup", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  login: (body: { email: string; password: string }) =>
    call<User>("/api/auth/login", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
  logout: () => call<{ ok: boolean }>("/api/auth/logout", { method: "POST" }),
  updateProfile: (body: { display_name?: string; shop_name?: string }) =>
    call<User>("/api/auth/me", patch(body)),
  changePassword: (body: { current_password: string; new_password: string }) =>
    call<{ ok: boolean }>("/api/auth/me/password", json(body)),

  // ---- the products (the caller's own catalogue)
  listMarbles: () => call<Marble[]>("/api/marbles"),
  /** One product, by its id. */
  getMarble: (id: string) => call<Marble>(`/api/marbles/${id}`),
  /** A product of the caller's own catalogue (a signed-in seller), or a customer's own tile. */
  createMarble: (form: FormData) => call<Marble>("/api/marbles", { method: "POST", body: form }),
  /** Change a product of the caller's own catalogue. */
  updateMarble: (id: string, p: TileDetails) => call<Marble>(`/api/marbles/${id}`, put(p)),
  /** A better photo for a product. */
  replaceMarblePhoto: (id: string, file: File) => {
    const form = new FormData();
    form.append("image", file);
    return call<Marble>(`/api/marbles/${id}/photo`, { method: "POST", body: form });
  },
  deleteMarble: (id: string) => call(`/api/marbles/${id}`, { method: "DELETE" }),

  // ---- the seller's own library (nobody else sees it)
  listSavedTiles: () => call<SavedTile[]>("/api/seller/tiles"),
  createSavedTile: (form: FormData) => call<SavedTile>("/api/seller/tiles", { method: "POST", body: form }),
  updateSavedTile: (id: string, p: TileDetails) => call<SavedTile>(`/api/seller/tiles/${id}`, put(p)),
  /** A better photo for a saved tile. */
  replaceSavedTilePhoto: (id: string, file: File) => {
    const form = new FormData();
    form.append("image", file);
    return call<SavedTile>(`/api/seller/tiles/${id}/photo`, { method: "POST", body: form });
  },
  deleteSavedTile: (id: string) => call(`/api/seller/tiles/${id}`, { method: "DELETE" }),
  /** Put a saved tile into the caller's own catalogue (its own copy of the photo). */
  publishSavedTile: (id: string, p: TileDetails) => call<Marble>(`/api/seller/tiles/${id}/publish`, json(p)),
  /** What the caller changed on their own photos (newest first). */
  listSellerHistory: () => call<ShopEvent[]>("/api/seller/history"),
  /** Remove a line of the history (the caller's own; the admin: anybody's). */
  deleteHistory: (id: string) => call(`/api/seller/history/${id}`, { method: "DELETE" }),

  // ---- the admin's views (every seller)
  listSellers: () => call<Seller[]>("/api/admin/sellers"),
  updateSeller: (id: string, body: { role?: "admin" | "seller"; is_active?: boolean; display_name?: string; shop_name?: string }) =>
    call<Seller>(`/api/admin/sellers/${id}`, patch(body)),
  resetSellerPassword: (id: string, password: string) =>
    call<{ ok: boolean }>(`/api/admin/sellers/${id}/reset-password`, json({ password })),
  listAllMarbles: (sellerId?: string) =>
    call<Marble[]>(`/api/admin/marbles${sellerId ? `?seller_id=${encodeURIComponent(sellerId)}` : ""}`),
  listAllTiles: (sellerId?: string) =>
    call<SavedTile[]>(`/api/admin/tiles${sellerId ? `?seller_id=${encodeURIComponent(sellerId)}` : ""}`),
  listAllHistory: (sellerId?: string) =>
    call<ShopEvent[]>(`/api/admin/history${sellerId ? `?seller_id=${encodeURIComponent(sellerId)}` : ""}`),
  /** What the training corpus holds. */
  adminTraining: () => call<TrainingSummary>("/api/admin/training"),
  /** Every room, newest first, with what was fixed and whether it is in the benchmark. */
  adminRooms: () => call<{ rooms: AdminRoom[]; total: number; benchmark_rooms: number }>("/api/admin/rooms"),
  /** The real-room benchmark: is this room in it ("This room is correct"). */
  benchmarkStatus: (roomId: string) => call<BenchmarkStatus>(`/api/admin/benchmark/${roomId}`),
  /** Save the room, as its surfaces are now, as ground truth (again, if it is in). */
  benchmarkAdd: (roomId: string) => call<BenchmarkStatus>(`/api/admin/benchmark/${roomId}`, { method: "POST" }),
  /** Remove a room with its scan, its selections and its fixes (the admin only). */
  deleteRoom: (roomId: string) =>
    call<{ ok: boolean; in_benchmark: boolean }>(`/api/admin/rooms/${roomId}`, { method: "DELETE" }),
  benchmarkRemove: (roomId: string) => call<BenchmarkStatus>(`/api/admin/benchmark/${roomId}`, { method: "DELETE" }),

  // ---- the room (the customer flow)
  createRoom: (form: FormData) => call<Room>("/api/rooms", { method: "POST", body: form }),
  /** A room with its current scan (reopened from its link). */
  getRoom: (roomId: string) => call<Room>(`/api/rooms/${roomId}`),
  addSurface: (roomId: string, p: AddSurfaceParams) =>
    call<Scan>(`/api/rooms/${roomId}/scan/surfaces`, json(p)),
  /** Take a surface out of the scan (a clad object's faces and a countertop's go with it). */
  removeSurface: (roomId: string, surfaceId: string) =>
    call<Scan>(`/api/rooms/${roomId}/scan/surfaces/${encodeURIComponent(surfaceId)}`, { method: "DELETE" }),
  saveSplits: (roomId: string, surfaceId: string, lines: [number, number, number, number][], parts: Record<string, string | null>) =>
    call<Scan>(`/api/rooms/${roomId}/scan/surfaces/${encodeURIComponent(surfaceId)}/splits`, put({ lines, parts })),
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
