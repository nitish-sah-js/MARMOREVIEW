import { useAdminRooms, type AdminRoomsProps } from "../hooks/useAdminRooms";
import { tilesLine } from "../lib/tilesLaid";
import { DeleteCross } from "./DeleteCross";
import { RoomTick, trainingLine } from "./RoomTick";

const roomCount = (n: number) => `${n} room${n === 1 ? "" : "s"}`;

/** The admin's rooms: first who uploaded some, then (`#admin=<seller>`) that seller's own,
 *  each with the tick that says, and sets, whether the model is trained on it. */
export function AdminRooms(props: AdminRoomsProps) {
  const v = useAdminRooms(props);
  const all = v.sellers ?? [];
  const errors = (
    <>
      {v.loadError && (
        <p className="error">
          Could not load the rooms ({v.loadError}). If the server was started before this update, restart it.
        </p>
      )}
      {v.error && <p className="error" role="alert">{v.error}</p>}
    </>
  );

  if (!v.sellerId) {
    return (
      <section className="panel">
        <div className="section-head">
          <h2>Rooms ({all.reduce((n, p) => n + p.rooms, 0)})</h2>
        </div>
        <p className="hint">Who uploaded rooms, the latest upload first. Click a name to see their photos.</p>
        {errors}
        <ul className="room-sellers">
          {all.map((p) => (
            <li key={p.owner_id}>
              <a href={`#admin=${p.owner_id}`}>
                <strong>{p.seller}</strong>
                {p.email !== p.seller && <span>{p.email}</span>}
                <span>
                  {roomCount(p.rooms)} · {p.saved} ticked
                  {p.changed > 0 && ` · ${p.changed} to tick again`}
                </span>
                <span>Last upload {new Date(p.last_at).toLocaleString()}</span>
              </a>
            </li>
          ))}
        </ul>
        {v.sellers?.length === 0 && <p className="hint">No rooms yet.</p>}
      </section>
    );
  }

  const rooms = v.list?.rooms ?? [];
  const visible = rooms.filter((r) => !v.onlyFixed || r.hand_surfaces > 0 || r.fixes > 0);
  return (
    <section className="panel">
      <a className="button ghost small" href="#admin">
        ← All sellers
      </a>
      <div className="section-head room-seller-head">
        <h2>
          {v.seller?.seller ?? "Rooms"} ({roomCount(v.list?.total ?? v.seller?.rooms ?? 0)}
          {v.seller && `, ${v.seller.saved} ticked`})
        </h2>
        <label className="hint">
          <input type="checkbox" checked={v.onlyFixed} onChange={(e) => v.setOnlyFixed(e.target.checked)} /> Only
          rooms fixed by hand
        </label>
      </div>
      <p className="hint">
        Newest first. Tick a room when every surface in it is right: it is the same as <em>This room is correct</em>,
        and the model is trained on the green ones. Amber: fixed again since you ticked it, tick it again.{" "}
        <em>Make this a demo room</em> gives every seller a copy to start from; who has which is set in{" "}
        <a href="#demo-rooms">Demo rooms</a>.
      </p>
      {errors}
      <div className="catalog">
        {visible.map((r) => (
          <figure key={r.id} className="card">
            <RoomTick room={r} busy={v.ticking.has(r.id)} onClick={() => void v.tick(r)} />
            <DeleteCross
              label={`Delete the room of ${new Date(r.created_at).toLocaleString()}`}
              disabled={v.busy || v.ticking.has(r.id)}
              onClick={() => void v.remove(r)}
            />
            <img src={r.image_url} alt={`Room ${r.id}`} loading="lazy" decoding="async" />
            <figcaption>
              <strong>{new Date(r.created_at).toLocaleString()}</strong>
              <span className={r.changed_since ? "error" : "hint"}>{trainingLine(r)}</span>
              {r.tiles.length > 0 && <span>{tilesLine(r.tiles)}</span>}
              {r.preset !== "none" && (
                <span className="hint">
                  {r.preset === "seller" ? "The seller's own preset" : "Demo room"}: {r.preset_name}
                </span>
              )}
              <span>
                {r.scan_status === "ok" ? `${r.surfaces} surface(s)` : "not scanned"} · {r.hand_surfaces} fixed by hand ·{" "}
                {r.fixes} fix(es) logged
              </span>
            </figcaption>
            <div className="card-actions">
              <a className="button small" href={`#room=${r.id}`}>
                Open
              </a>
              {r.last_render_url && (
                <a className="button ghost small" href={r.last_render_url} target="_blank" rel="noreferrer">
                  Last picture
                </a>
              )}
              <button className="ghost small" disabled={v.busy} onClick={() => void v.share(r)}>
                Make this a demo room
              </button>
            </div>
          </figure>
        ))}
      </div>
      {v.list && rooms.length === 0 && <p className="hint">No rooms.</p>}
      {rooms.length > 0 && visible.length === 0 && <p className="hint">None of the rooms shown was fixed by hand.</p>}
      {v.list && v.list.total > rooms.length && (
        <p className="hint">
          {rooms.length} of {v.list.total} rooms shown.{" "}
          <button className="small" disabled={v.busy} onClick={() => void v.more()}>
            Show more
          </button>
        </p>
      )}
    </section>
  );
}
