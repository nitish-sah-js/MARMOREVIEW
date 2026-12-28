/** The admin's views: every seller, every room, the training corpus, the benchmark. */
import { call, json, patch, put, sellerQuery } from "./client";
import type {
  AdminRoom,
  BenchmarkStatus,
  DemoRoom,
  LabelCheck,
  Marble,
  Preset,
  RoomSeller,
  Seller,
  TileUse,
  TrainingSummary,
} from "./types";

export const admin = {
  listSellers: () => call<Seller[]>("/api/admin/sellers"),
  updateSeller: (id: string, body: { role?: "admin" | "seller"; is_active?: boolean; display_name?: string; shop_name?: string }) =>
    call<Seller>(`/api/admin/sellers/${id}`, patch(body)),
  resetSellerPassword: (id: string, password: string) =>
    call<{ ok: boolean }>(`/api/admin/sellers/${id}/reset-password`, json({ password })),
  listAllMarbles: (sellerId?: string) =>
    call<Marble[]>(`/api/admin/marbles${sellerQuery(sellerId)}`),
  /** What the training corpus holds. */
  adminTraining: () => call<TrainingSummary>("/api/admin/training"),
  /** Who uploaded rooms, the latest upload first, and how many of each are saved as correct. */
  roomSellers: () => call<RoomSeller[]>("/api/admin/room-sellers"),
  /** One seller's rooms, newest first, fifty at a time from `offset`: what was laid on each,
   *  what was fixed and whether it is in the benchmark. */
  adminRooms: (sellerId: string, offset = 0) =>
    call<{ rooms: AdminRoom[]; total: number; benchmark_rooms: number }>(
      `/api/admin/rooms${sellerQuery(sellerId)}${offset ? `&offset=${offset}` : ""}`),
  /** Make a preset every seller has from this room (a copy: the room stays its seller's). */
  sharePreset: (roomId: string, name: string) => call<Preset>(`/api/admin/rooms/${roomId}/preset`, json({ name })),
  /** The demo rooms, newest first, and which sellers have each. */
  demoRooms: () => call<DemoRoom[]>("/api/admin/demo-rooms"),
  /** Make a room of the admin's own a demo room, or change one. */
  saveDemoRoom: (roomId: string, body: { name: string; category: string; everyone: boolean }) =>
    call<DemoRoom>(`/api/admin/demo-rooms/${roomId}`, put(body)),
  /** The demo rooms this seller has: exactly these, and the ones every seller has. */
  giveDemoRooms: (sellerId: string, roomIds: string[]) =>
    call<{ room_ids: string[] }>(`/api/admin/sellers/${sellerId}/demo-rooms`, put({ room_ids: roomIds })),
  /** The tiles laid on the most rooms, first. */
  tileUse: () => call<TileUse[]>("/api/admin/tile-use"),
  /** The real-room benchmark: is this room in it ("This room is correct"). */
  benchmarkStatus: (roomId: string) => call<BenchmarkStatus>(`/api/admin/benchmark/${roomId}`),
  /** Save the room, as its surfaces are now, as ground truth (again, if it is in). */
  benchmarkAdd: (roomId: string) => call<BenchmarkStatus>(`/api/admin/benchmark/${roomId}`, { method: "POST" }),
  /** Remove a room with its scan, its selections and its fixes (the admin only). */
  deleteRoom: (roomId: string) =>
    call<{ ok: boolean; in_benchmark: boolean }>(`/api/admin/rooms/${roomId}`, { method: "DELETE" }),
  /** The model check: what the label model called floor / wall / countertop against what the scan tiles. */
  labelCheck: (roomId: string) => call<LabelCheck>(`/api/admin/rooms/${roomId}/label-check`),
  benchmarkRemove: (roomId: string) => call<BenchmarkStatus>(`/api/admin/benchmark/${roomId}`, { method: "DELETE" }),
};
