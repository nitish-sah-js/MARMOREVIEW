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
  /** what the seller says: one of `lib/colours.ts`, or "" for none */
  colour: string;
  /** the collection it belongs to ("" for none) */
  collection: string;
  image_url: string;
  surfaces: Kind[];
  /** the seller (or the admin) it belongs to */
  owner_id: string;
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

/** What a product's details are set to (the surfaces as the API takes them: a comma list). */
export interface TileDetails {
  name?: string;
  width_mm?: number;
  height_mm?: number;
  finish?: Finish;
  colour?: string;
  collection?: string;
  surfaces?: string;
  thickness_mm?: number;
  overhang_mm?: number;
  edge_profile?: EdgeProfile;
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
  /** What the room is called when it is kept as a preset (and whether every seller has it). */
  preset?: { name: string; shared: boolean } | null;
  /** Whether the room is the signed-in person's own (the admin has every room open). */
  mine?: boolean;
  scan: Scan;
}

/** A room to start from: the caller's own preset, or one the admin shares. */
export interface Preset {
  id: string;
  name: string;
  shared: boolean;
  image_url: string;
  width: number;
  height: number;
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
  /** "+" and the digits, country code first; "" when not given */
  phone: string;
  phone_is_whatsapp: boolean;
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
  owner_id: string;
  /** Whose it is: the shop's name, the person's, or their email. */
  seller: string;
  preset: "none" | "seller" | "shared";
  preset_name: string;
  /** What was laid on it, oldest first. */
  tiles: { surface: Kind; name: string }[];
  /** Its last finished picture (null: nothing was laid on it yet). */
  last_render_url: string | null;
}

/** A tile and the number of rooms it was laid on (the admin's "Tiles tried"). */
export interface TileUse {
  marble_id: string;
  name: string;
  seller: string;
  rooms: number;
  last_at: string;
}

/** The computer's side of a QR: what it asks by, and the code the phone gets. */
export interface PhoneLink {
  id: string;
  code: string;
  /** The app's address for a phone, when the server was told it. */
  public_url: string | null;
}

/** `opened`: the phone has the page; `arrived`: its photo is there. */
export type PhoneState = "waiting" | "opened" | "arrived";

/** A seller, as the admin sees them. */
export interface Seller extends User {
  products: number;
}
