import { useCallback, useEffect, useState } from "react";
import {
  api,
  ApiError,
  type AdminRoom,
  type Marble,
  type SavedTile,
  type Seller,
  type ShopEvent,
  type TrainingSummary,
} from "../api";
import { DeleteCross } from "../components/DeleteCross";

/** The admin's view: every seller, everything they uploaded, everything they
 *  changed, and the training corpus it all goes into.
 *
 *  The sellers' own libraries and edits are here, and only here: a seller sees
 *  their own, nobody sees anybody else's. */
export function Admin({ onRoomDeleted, onChange }: { onRoomDeleted?: (id: string) => void; onChange?: () => void }) {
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

  return (
    <div className="admin">
      {error && <p className="error">{error}</p>}

      <section className="panel">
        <div className="section-head">
          <h2>Sellers ({sellers.length})</h2>
        </div>
        <p className="hint">Every account. Only the admin sees the sellers' libraries and their edits.</p>
        <table className="admin-table">
          <thead>
            <tr>
              <th>Email</th>
              <th>Name</th>
              <th>Role</th>
              <th>Products</th>
              <th>Tiles</th>
              <th>Last seen</th>
              <th />
            </tr>
          </thead>
          <tbody>
            {sellers.map((s) => (
              <tr key={s.id}>
                <td>{s.email}</td>
                <td>{s.display_name || s.shop_name || "—"}</td>
                <td>
                  <select value={s.role} onChange={(e) => void setRole(s, e.target.value as "admin" | "seller")} disabled={busy}>
                    <option value="seller">seller</option>
                    <option value="admin">admin</option>
                  </select>
                </td>
                <td>{s.products}</td>
                <td>{s.tiles}</td>
                <td className="hint">{s.last_login_at ? new Date(s.last_login_at).toLocaleString() : "never"}</td>
                <td>
                  <div className="card-actions">
                    <button className="small" disabled={busy} onClick={() => void setActive(s, !s.is_active)}>
                      {s.is_active ? "Deactivate" : "Activate"}
                    </button>
                    <button className="ghost small" disabled={busy} onClick={() => void resetPassword(s)}>
                      Reset password
                    </button>
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="panel">
        <div className="section-head">
          <h2>Rooms ({rooms?.total ?? 0})</h2>
          <label className="hint">
            <input type="checkbox" checked={onlyFixed} onChange={(e) => setOnlyFixed(e.target.checked)} /> Only
            rooms fixed by hand
          </label>
        </div>
        <p className="hint">
          Every uploaded room, newest first. Open one, check that every surface is right, and press{" "}
          <em>This room is correct</em> to save it to the benchmark ({rooms?.benchmark_rooms ?? 0} saved so far).
        </p>
        {roomsError && (
          <p className="error">
            Could not load the rooms ({roomsError}). If the server was started before this update, restart it.
          </p>
        )}
        <div className="catalog">
          {(rooms?.rooms ?? [])
            .filter((r) => !onlyFixed || r.hand_surfaces > 0 || r.fixes > 0)
            .map((r) => (
              <figure key={r.id} className="card">
                <DeleteCross label={`Delete the room of ${new Date(r.created_at).toLocaleString()}`}
                  disabled={busy} onClick={() => void removeRoom(r)} />
                <img src={r.image_url} alt={`Room ${r.id}`} />
                <figcaption>
                  <strong>{new Date(r.created_at).toLocaleString()}</strong>
                  <span>
                    {r.scan_status === "ok" ? `${r.surfaces} surface(s)` : "not scanned"} · {r.hand_surfaces} fixed by
                    hand · {r.fixes} fix(es) logged
                  </span>
                  <span className={r.changed_since ? "error" : "hint"}>
                    {r.in_benchmark
                      ? r.changed_since
                        ? "In the benchmark, fixed again since: save again"
                        : "In the benchmark"
                      : "Not in the benchmark"}
                  </span>
                  <a className="button small" href={`#room=${r.id}`}>
                    Open
                  </a>
                </figcaption>
              </figure>
            ))}
        </div>
        {rooms && (rooms.rooms ?? []).length === 0 && <p className="hint">No rooms yet.</p>}
        {rooms && rooms.total > (rooms.rooms ?? []).length && (
          <p className="hint">The newest {(rooms.rooms ?? []).length} of {rooms.total} are shown.</p>
        )}
      </section>

      <section className="panel">
        <div className="section-head">
          <h2>Training corpus</h2>
        </div>
        {training ? (
          <>
            <p className="hint">
              {training.products} product(s), {training.photos} photo(s) and {training.edits} edit(s) kept from{" "}
              {training.sellers.length} seller(s).
            </p>
            <table className="admin-table">
              <thead>
                <tr>
                  <th>Seller</th>
                  <th>Products</th>
                  <th>Photos</th>
                  <th>Edits</th>
                </tr>
              </thead>
              <tbody>
                {training.sellers.map((s) => (
                  <tr key={s.seller_id}>
                    <td>{s.seller_id}</td>
                    <td>{s.products}</td>
                    <td>{s.photos}</td>
                    <td>{s.edits}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        ) : (
          <p className="hint">Nothing yet.</p>
        )}
      </section>

      <section className="panel">
        <div className="section-head">
          <h2>Products ({marbles.length})</h2>
          <select value={filter} onChange={(e) => setFilter(e.target.value)}>
            <option value="">Every seller</option>
            {sellers.map((s) => (
              <option key={s.id} value={s.id}>
                {s.email}
              </option>
            ))}
          </select>
        </div>
        <div className="catalog">
          {marbles.map((m) => (
            <figure key={m.id} className="card">
              <DeleteCross label={`Delete ${m.name}`} disabled={busy} onClick={() => void removeProduct(m)} />
              <img src={m.image_url} alt={m.name} />
              <figcaption>
                <strong>{m.name}</strong>
                <span>
                  {m.width_mm}×{m.height_mm} mm · {m.finish}
                </span>
                <span className="hint">{m.seller || m.owner_id || "—"}</span>
              </figcaption>
            </figure>
          ))}
        </div>
        {marbles.length === 0 && <p className="hint">No products.</p>}
      </section>

      <section className="panel">
        <div className="section-head">
          <h2>Saved photos ({tiles.length})</h2>
        </div>
        <p className="hint">The sellers' own libraries. Only the admin sees these.</p>
        <div className="catalog">
          {tiles.map((t) => (
            <figure key={t.id} className="card">
              <DeleteCross label={`Delete the saved photo ${t.name}`} disabled={busy} onClick={() => void removeTile(t)} />
              <img src={t.image_url} alt={t.name} />
              <figcaption>
                <strong>{t.name}</strong>
                <span>
                  {t.width_mm}×{t.height_mm} mm · {t.finish}
                </span>
                <span className="hint">{t.seller || t.owner_id || "—"}</span>
              </figcaption>
            </figure>
          ))}
        </div>
        {tiles.length === 0 && <p className="hint">No saved tiles.</p>}
      </section>

      <section className="panel">
        <div className="section-head">
          <h2>Edits ({history.length})</h2>
        </div>
        <p className="hint">What every seller changed on their photos, newest first.</p>
        <ul className="history">
          {history.map((h) => (
            <li key={h.id}>
              {h.image_url ? <img src={h.image_url} alt="" /> : <span className="history-mark" aria-hidden="true" />}
              <div>
                <strong>{h.what}</strong>
                <span className="hint">
                  {h.seller || h.owner_id || "—"} · {new Date(h.at).toLocaleString()}
                </span>
              </div>
              <DeleteCross label={`Delete the history line: ${h.what}`} disabled={busy} onClick={() => void removeEdit(h)} />
            </li>
          ))}
        </ul>
        {history.length === 0 && <p className="hint">Nothing yet.</p>}
      </section>
    </div>
  );
}
