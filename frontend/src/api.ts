export type Finish = "polished" | "honed" | "matte";
export type Surface = "floor" | "wall" | "countertop";
export type Layout = "straight" | "staggered" | "continuous";
export type Pt = [number, number];

export interface Marble {
  id: string;
  name: string;
  width_mm: number;
  height_mm: number;
  finish: Finish;
  image_url: string;
  surfaces: Surface[];
  source: "shop" | "customer";
}

export type ScanKind = "floor" | "wall" | "countertop" | "counter_edge";

export interface ScanSurface {
  id: string;
  kind: ScanKind;
  label: string;
  quad: Pt[];
  width_mm: number;
  height_mm: number;
  offset_mm: Pt;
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
  kind: ScanKind;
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
  /** points = measured 3D (AI), vanishing = from straight lines, fallback = rough guess */
  geometry_source: "points" | "vanishing" | "fallback";
  focal_px: number;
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
  /** A customer's own tile (form has source=customer and session_id). */
  createMarble: (form: FormData) => call<Marble>("/api/marbles", { method: "POST", body: form }),
  // Shop only: these send the shop key.
  listAllMarbles: () => call<Marble[]>("/api/marbles?all=true", { headers: shopHeaders() }),
  createShopMarble: (form: FormData) =>
    call<Marble>("/api/marbles", { method: "POST", body: form, headers: shopHeaders() }),
  deleteMarble: (id: string) => call(`/api/marbles/${id}`, { method: "DELETE", headers: shopHeaders() }),
  createRoom: (file: File) => {
    const form = new FormData();
    form.append("image", file);
    return call<Room>("/api/rooms", { method: "POST", body: form });
  },
  getScan: (roomId: string) => call<Scan>(`/api/rooms/${roomId}/scan`),
  addSurface: (roomId: string, p: AddSurfaceParams) =>
    call<Scan>(`/api/rooms/${roomId}/scan/surfaces`, json(p)),
  compose: (roomId: string, layers: ComposeLayer[]) =>
    call<{ image_url: string }>(`/api/rooms/${roomId}/compose`, json({ layers })),
  segment: (roomId: string, points: Pt[], labels: number[], surface: Surface) =>
    call<Segmentation>(`/api/rooms/${roomId}/segment`, json({ points, labels, surface })),
  render: (p: RenderParams) =>
    call<{ image_url: string; quad_height_mm: number }>("/api/render", json(p)),
};
