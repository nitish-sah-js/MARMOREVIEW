/** The shapes the API answers with and takes: one file, so the calls and the pages name the same ones. */

export type Finish = "polished" | "honed" | "matte";
/** The kinds of surface a product can be offered for (and the catalogue's tabs). */
export type Kind = "floor" | "wall" | "countertop";
export type Layout = "straight" | "staggered" | "continuous";
export type Pt = [number, number];
/** A tile's four corners in a photo: top-left, top-right, bottom-right, bottom-left, 0..1 of the upright photo. */
export type Corners = [Pt, Pt, Pt, Pt];

/** Where the server found the tile in a photo. `found` false: the corners are the whole photo.
 *  `aspect` is the shape the photo shows (width / height, an estimate); `sharp` null: no reading. */
export interface TileFind {
  corners: Corners;
  found: boolean;
  aspect: number;
  blur_px: number | null;
  sharp: boolean | null;
}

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
  surfaces: Kind[];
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
  surfaces: Kind[];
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
type ScanKind = Kind | "counter_edge";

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

/** What the compose says of the skirting: as drawn, or "none" where the switch can do nothing
 *  (a server that sends no such key is read the same way). */
export type SkirtingState = "on" | "off" | "none";

export interface ComposeAnswer {
  image_url: string;
  skirting?: SkirtingState;
}

/** A share of a room just made: the token its link carries (`backend/app/api/share.py`). */
export interface ShareMade {
  token: string;
  room_id: string;
  /** the products it shows: the ones named, and the tiles the room's split parts carry */
  marble_ids: string[];
}

/** A share link opened: its room, and the products it shows there. */
export interface OpenedShare {
  room_id: string;
  products: Marble[];
}

export interface AddSurfaceParams {
  kind: Kind;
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
  surface: Kind;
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
  surface?: Kind;
  /** the customer typed or measured the width (else the room's own size for the quad is drawn) */
  width_set?: boolean;
}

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
