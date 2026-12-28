import { AdminRooms } from "../components/AdminRooms";
import { DeleteCross } from "../components/DeleteCross";
import { useAdmin } from "../hooks/useAdmin";
import { ErrorNote } from "../components/ErrorNote";

/** The admin's view: every seller, the rooms each of them uploaded, the
 *  tiles tried most, every product, and the training corpus the sellers' uploads and
 *  edits go into.
 *
 *  Every seller's catalogue is here, and only here: a seller sees their own,
 *  nobody sees anybody else's. */
export function Admin(props: { onRoomDeleted?: (id: string) => void; onChange?: () => void }) {
  const {
    busy,
    error,
    filter,
    marbles,
    reload,
    removeProduct,
    resetPassword,
    sellers,
    setActive,
    setFilter,
    setRole,
    tileUse,
    training,
  } = useAdmin(props);

  return (
    <div className="admin">
      <ErrorNote message={error} />

      <section className="panel">
        <div className="section-head">
          <h2>Sellers ({sellers.length})</h2>
        </div>
        <p className="hint">Every account. Only the admin sees every seller's catalogue.</p>
        <div className="table-scroll">
        <table className="admin-table">
          <thead>
            <tr>
              <th>Email</th>
              <th>Name</th>
              <th>Role</th>
              <th>Products</th>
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
        </div>
      </section>

      <AdminRooms onRoomDeleted={props.onRoomDeleted} onChange={reload} />

      <section className="panel">
        <div className="section-head">
          <h2>Tiles tried</h2>
        </div>
        <p className="hint">The tiles laid on the most rooms, first.</p>
        {tileUse.length > 0 ? (
          <div className="table-scroll">
            <table className="admin-table">
              <thead>
                <tr>
                  <th>Tile</th>
                  <th>Seller</th>
                  <th>Rooms</th>
                </tr>
              </thead>
              <tbody>
                {tileUse.map((t) => (
                  <tr key={t.marble_id}>
                    <td>{t.name}</td>
                    <td>{t.seller || "—"}</td>
                    <td>{t.rooms}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="hint">No tile was laid on a room yet.</p>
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
            <div className="table-scroll">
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
        </div>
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
              <img src={m.image_url} alt={m.name} loading="lazy" decoding="async" />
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
    </div>
  );
}
