/**
 * The logic of the Admin page: its requests, the state they feed, and what a click does.
 * The page itself (`pages/Admin.tsx`) only renders what this hands it.
 */
import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type AdminRoom, type Marble, type SavedTile, type Seller, type ShopEvent, type TrainingSummary } from "../api";

export function useAdmin(props: { onRoomDeleted?: (id: string) => void; onChange?: () => void }) {
  const { onRoomDeleted, onChange } = props;
  const [sellers, setSellers] = useState<Seller[]>([]);
  const [marbles, setMarbles] = useState<Marble[]>([]);
  const [tiles, setTiles] = useState<SavedTile[]>([]);
  const [history, setHistory] = useState<ShopEvent[]>([]);
  const [training, setTraining] = useState<TrainingSummary | null>(null);
  const [rooms, setRooms] = useState<{ rooms: AdminRoom[]; total: number; benchmark_rooms: number } | null>(null);
  const [onlyFixed, setOnlyFixed] = useState(false);
  const [roomsError, setRoomsError] = useState<string | null>(null);
  const [filter, setFilter] = useState<string>("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      // The rooms load on their own: a failure there must not empty the rest of the page.
      api.adminRooms().then(
        (r) => {
          setRooms(r);
          setRoomsError(null);
        },
        (e) => setRoomsError(e instanceof ApiError ? e.message : (e as Error).message),
      );
      // Each list shows as it arrives: waiting for all of them, the tiles' photos
      // stayed away until the slowest list (the corpus's summary) had answered.
      setError(null);
      const show = <T,>(p: Promise<T>, set: (v: T) => void) =>
        p.then(set, (e) => setError(e instanceof ApiError ? e.message : (e as Error).message));
      await Promise.all([
        show(api.listSellers(), setSellers),
        show(api.listAllMarbles(filter || undefined), setMarbles),
        show(api.listAllTiles(filter || undefined), setTiles),
        show(api.listAllHistory(filter || undefined), setHistory),
        show(api.adminTraining(), setTraining),
      ]);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : (e as Error).message);
    }
  }, [filter]);

  useEffect(() => {
    void load();
  }, [load]);

  /** Delete something for good, after asking; the page is read again. */
  async function remove(question: string, run: () => Promise<unknown>, after?: () => void) {
    if (!window.confirm(question)) return;
    setBusy(true);
    setError(null);
    try {
      await run();
      after?.();
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : (e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const removeRoom = (r: AdminRoom) =>
    remove(
      `Delete this room (${new Date(r.created_at).toLocaleString()})? Its photo, its scan, its selections and ` +
        `its ${r.fixes} logged fix(es) are removed. This cannot be undone.` +
        (r.in_benchmark ? " The benchmark keeps its own saved copy." : ""),
      () => api.deleteRoom(r.id),
      () => onRoomDeleted?.(r.id),
    );
  const removeProduct = (m: Marble) =>
    remove(`Delete "${m.name}" from ${m.seller || "its seller"}'s catalog? This cannot be undone.`,
      () => api.deleteMarble(m.id), onChange);
  const removeTile = (t: SavedTile) =>
    remove(`Delete the saved photo "${t.name}" of ${t.seller || "its seller"}? This cannot be undone.`,
      () => api.deleteSavedTile(t.id));
  const removeEdit = (h: ShopEvent) =>
    remove(`Delete this line of the history ("${h.what}")? Only the line goes, not the photo.`,
      () => api.deleteHistory(h.id));

  async function setActive(seller: Seller, active: boolean) {
    setBusy(true);
    try {
      await api.updateSeller(seller.id, { is_active: active });
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : (e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function setRole(seller: Seller, role: "admin" | "seller") {
    setBusy(true);
    try {
      await api.updateSeller(seller.id, { role });
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : (e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  /** Set a new password for a seller (they lost it). Every session of that
   *  account ends with it. */
  async function resetPassword(seller: Seller) {
    const password = window.prompt(`The new password for ${seller.email}:`);
    if (!password) return;
    setBusy(true);
    setError(null);
    try {
      await api.resetSellerPassword(seller.id, password);
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : (e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return {
    busy,
    error,
    filter,
    history,
    marbles,
    onlyFixed,
    removeEdit,
    removeProduct,
    removeRoom,
    removeTile,
    resetPassword,
    rooms,
    roomsError,
    sellers,
    setActive,
    setFilter,
    setOnlyFixed,
    setRole,
    tiles,
    training,
  };
}
