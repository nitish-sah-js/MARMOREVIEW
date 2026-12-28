/**
 * The logic of the Admin page: its requests, the state they feed, and what a click does.
 * The page itself (`pages/Admin.tsx`) only renders what this hands it. The rooms are a
 * hook of their own (`useAdminRooms.ts`).
 */
import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type Marble, type Seller, type TileUse, type TrainingSummary } from "../api";

export function useAdmin({ onChange }: { onChange?: () => void }) {
  const [sellers, setSellers] = useState<Seller[]>([]);
  const [marbles, setMarbles] = useState<Marble[]>([]);
  const [training, setTraining] = useState<TrainingSummary | null>(null);
  const [tileUse, setTileUse] = useState<TileUse[]>([]);
  const [filter, setFilter] = useState<string>("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      // Each list shows as it arrives: waiting for all of them, the products' photos
      // stayed away until the slowest list (the corpus's summary) had answered.
      setError(null);
      const show = <T,>(p: Promise<T>, set: (v: T) => void) =>
        p.then(set, (e) => setError(e instanceof ApiError ? e.message : (e as Error).message));
      await Promise.all([
        show(api.listSellers(), setSellers),
        show(api.listAllMarbles(filter || undefined), setMarbles),
        show(api.adminTraining(), setTraining),
        show(api.tileUse(), setTileUse),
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

  const removeProduct = (m: Marble) =>
    remove(`Delete "${m.name}" from ${m.seller || "its seller"}'s catalog? This cannot be undone.`,
      () => api.deleteMarble(m.id), onChange);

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
    marbles,
    reload: load,
    removeProduct,
    resetPassword,
    sellers,
    setActive,
    setFilter,
    setRole,
    tileUse,
    training,
  };
}
