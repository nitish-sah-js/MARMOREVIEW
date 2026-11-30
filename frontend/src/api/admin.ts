/** The admin's views: every seller, every room, the training corpus, the benchmark. */
import { call, json, patch, sellerQuery } from "./client";
import type {
  AdminRoom,
  BenchmarkStatus,
  Marble,
  SavedTile,
  Seller,
  ShopEvent,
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
  listAllTiles: (sellerId?: string) =>
    call<SavedTile[]>(`/api/admin/tiles${sellerQuery(sellerId)}`),
  listAllHistory: (sellerId?: string) =>
    call<ShopEvent[]>(`/api/admin/history${sellerQuery(sellerId)}`),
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
};
