import type { DemoRoom, Seller } from "../api";
import { DeleteCross } from "../components/DeleteCross";
import { ErrorNote } from "../components/ErrorNote";
import { PhotoInput } from "../components/PhotoInput";
import { useDemoRooms } from "../hooks/useDemoRooms";
import { ROOM_KINDS } from "../lib/demoRooms";
import { aheadWords } from "../lib/roomUpload";

const nameOf = (s: Seller) => s.shop_name || s.display_name || s.email;
const has = (room: DemoRoom, seller: Seller) => room.everyone || room.sellers.includes(seller.id);

/** The admin's demo rooms: a photo is scanned here, its surfaces checked and corrected in the room
 *  view, and the room given to every seller or to some. A seller starts from a copy, with no scan. */
export function DemoRooms({ onRoomDeleted }: { onRoomDeleted?: (id: string) => void }) {
  const d = useDemoRooms(onRoomDeleted);
  const rooms = d.rooms ?? [];
  const { seller } = d;

  return (
    <div className="admin demo-admin">
      <ErrorNote message={d.error} />

      <section className="panel">
        <div className="section-head">
          <h2>Demo rooms ({rooms.length})</h2>
          <div className="demo-add">
            <label className={"button only-touch" + (d.scanning ? " disabled" : "")}>
              <PhotoInput hidden capture="environment" disabled={d.scanning} onFile={(f) => void d.add(f)} />
              Take a photo
            </label>
            <label className={"button primary" + (d.scanning ? " disabled" : "")}>
              <PhotoInput hidden disabled={d.scanning} onFile={(f) => void d.add(f)} />
              Upload a photo
            </label>
          </div>
        </div>
        <p className="hint">
          Upload a room, check its surfaces with <em>Check and edit</em>, then choose who has it. Until then no seller
          sees it.
        </p>
        {d.scanning && (
          <p className="demo-scanning" role="status">
            <span className="spinner" /> Scanning the room… {aheadWords(d.ahead)}
          </p>
        )}
        {d.rooms && rooms.length === 0 && !d.scanning && <p className="hint">No demo rooms yet.</p>}
        <div className="demo-grid">
          {rooms.map((r) => (
            <figure key={r.id} className="card demo-card">
              <DeleteCross label={`Delete ${r.name}`} disabled={d.busy} onClick={() => void d.remove(r)} />
              <img src={r.image_url} alt={r.name} loading="lazy" decoding="async" />
              <figcaption>
                <input
                  key={r.name}
                  aria-label="Name"
                  defaultValue={r.name}
                  maxLength={80}
                  onKeyDown={(e) => e.key === "Enter" && e.currentTarget.blur()}
                  onBlur={(e) => {
                    const name = e.target.value.trim();
                    if (!name) e.target.value = r.name;
                    else if (name !== r.name) d.save(r.id, { name });
                  }}
                />
                <select aria-label="Kind of room" value={r.category} onChange={(e) => d.save(r.id, { category: e.target.value })}>
                  <option value="">Kind of room…</option>
                  {ROOM_KINDS.map((kind) => (
                    <option key={kind}>{kind}</option>
                  ))}
                </select>
                <label className="demo-tick">
                  <input type="checkbox" checked={r.everyone} onChange={(e) => d.save(r.id, { everyone: e.target.checked })} />
                  Every seller
                </label>
                <span className="hint">
                  {r.surfaces > 0 ? `${r.surfaces} surface${r.surfaces === 1 ? "" : "s"}` : "No surface found: mark them by hand"}
                  {r.hand_surfaces > 0 && `, ${r.hand_surfaces} by hand`}
                  {!r.everyone && ` · ${r.sellers.length ? `${r.sellers.length} seller${r.sellers.length === 1 ? "" : "s"}` : "nobody has it yet"}`}
                </span>
              </figcaption>
              <div className="card-actions">
                <a className="button small" href={`#room=${r.id}`}>
                  Check and edit
                </a>
              </div>
            </figure>
          ))}
        </div>
      </section>

      {rooms.length > 0 && (
        <section className="panel">
          <h2>Who has which</h2>
          {!seller && <p className="hint">No sellers yet.</p>}
          {seller && (
            <div className="demo-give">
              <div className="demo-sellers" role="radiogroup" aria-label="Seller">
                {d.sellers.map((s) => (
                  <button
                    key={s.id}
                    type="button"
                    role="radio"
                    aria-checked={s.id === seller.id}
                    className={s.id === seller.id ? "active" : ""}
                    title={s.email}
                    onClick={() => d.setSellerId(s.id)}
                  >
                    <span>{nameOf(s)}</span>
                    <small>
                      {rooms.filter((r) => has(r, s)).length} of {rooms.length}
                    </small>
                  </button>
                ))}
              </div>
              <div>
                <div className="section-head">
                  <strong>{nameOf(seller)}</strong>
                  <div className="demo-add">
                    <button type="button" className="small" onClick={() => d.give(seller.id, rooms.map((r) => r.id))}>
                      All
                    </button>
                    <button type="button" className="ghost small" onClick={() => d.give(seller.id, [])}>
                      None
                    </button>
                  </div>
                </div>
                <div className="demo-picks">
                  {rooms.map((r) => (
                    <label key={r.id} className={"demo-pick" + (has(r, seller) ? " on" : "")}>
                      <img src={r.image_url} alt="" loading="lazy" />
                      <input
                        type="checkbox"
                        checked={has(r, seller)}
                        disabled={r.everyone}
                        onChange={(e) => {
                          const now = rooms.filter((x) => x.sellers.includes(seller.id) && x.id !== r.id).map((x) => x.id);
                          d.give(seller.id, e.target.checked ? [...now, r.id] : now);
                        }}
                      />
                      <span>
                        {r.name}
                        {r.everyone && <small>Every seller</small>}
                      </span>
                    </label>
                  ))}
                </div>
              </div>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
