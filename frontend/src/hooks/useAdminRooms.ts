/**
 * The admin's rooms: who uploaded some, then one seller's own (the address says whose:
 * `#admin=<their id>`, so "Open" and the browser's Back return to the same seller), and
 * the tick that saves a room as correct.
 */
import { useCallback, useEffect, useRef, useState } from "react";

import { api, type AdminRoom, type RoomSeller } from "../api";
import { useHash } from "./useHash";

const message = (e: unknown) => (e as Error).message;
const add = (all: ReadonlySet<string>, id: string) => new Set(all).add(id);
const without = (all: ReadonlySet<string>, id: string) => new Set([...all].filter((x) => x !== id));

export interface AdminRoomsProps {
  onRoomDeleted?: (id: string) => void;
  /** A room was deleted or made a demo room: the page's other lists may have changed. */
  onChange?: () => void;
}

export function useAdminRooms({ onRoomDeleted, onChange }: AdminRoomsProps) {
  const sellerId = useHash().match(/^#admin=([\w-]+)$/)?.[1] ?? null;
  const [sellers, setSellers] = useState<RoomSeller[] | null>(null);
  const [list, setList] = useState<{ of: string; rooms: AdminRoom[]; total: number } | null>(null);
  const [onlyFixed, setOnlyFixed] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // The rooms being saved: several may be ticked one after the other without waiting.
  const [ticking, setTicking] = useState<ReadonlySet<string>>(new Set());
  const shown = useRef(sellerId); // an answer about a seller left since is not shown
  shown.current = sellerId;

  const load = useCallback(async () => {
    const people = api.roomSellers().then(setSellers);
    const rooms = sellerId
      ? api.adminRooms(sellerId).then((r) => {
          if (shown.current === sellerId) setList({ of: sellerId, rooms: r.rooms, total: r.total });
        })
      : null;
    try {
      await Promise.all([people, rooms]);
      setLoadError(null);
    } catch (e) {
      setLoadError(message(e));
    }
  }, [sellerId]);

  useEffect(() => {
    setError(null);
    void load();
  }, [load]);

  async function act(run: () => Promise<unknown>) {
    setBusy(true);
    setError(null);
    try {
      await run();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }

  /** The next fifty rooms, under the ones already shown. */
  const more = () =>
    act(async () => {
      if (!sellerId || list?.of !== sellerId) return;
      const next = await api.adminRooms(sellerId, list.rooms.length);
      setList((now) => (now?.of === sellerId ? { ...now, total: next.total, rooms: [...now.rooms, ...next.rooms] } : now));
    });

  /** The tick: save the room as correct ("This room is correct"), or take a saved one out.
   *  One fixed again since it was saved is saved again. */
  async function tick(r: AdminRoom) {
    if (ticking.has(r.id)) return;
    setTicking((now) => add(now, r.id));
    setError(null);
    try {
      const takeOut = r.in_benchmark && !r.changed_since;
      const s = await (takeOut ? api.benchmarkRemove(r.id) : api.benchmarkAdd(r.id));
      const after = { in_benchmark: s.in_benchmark, changed_since: s.changed_since };
      setList((now) => now && { ...now, rooms: now.rooms.map((x) => (x.id === r.id ? { ...x, ...after } : x)) });
      const saved = (x: typeof after) => Number(x.in_benchmark && !x.changed_since);
      setSellers((now) => now && now.map((p) => (p.owner_id !== r.owner_id ? p : {
        ...p,
        saved: p.saved + saved(after) - saved(r),
        changed: p.changed + Number(after.changed_since) - Number(r.changed_since),
      })));
    } catch (e) {
      setError(`The room of ${new Date(r.created_at).toLocaleString()} was not changed: ${message(e)}`);
    } finally {
      setTicking((now) => without(now, r.id));
    }
  }

  /** Delete a room for good, after asking. */
  async function remove(r: AdminRoom) {
    const question =
      `Delete this room (${new Date(r.created_at).toLocaleString()})? Its photo, its scan, its selections and ` +
      `its ${r.fixes} logged fix(es) are removed. This cannot be undone.` +
      (r.in_benchmark ? " The benchmark keeps its own saved copy." : "");
    if (!window.confirm(question)) return;
    await act(async () => {
      await api.deleteRoom(r.id);
      onRoomDeleted?.(r.id);
      onChange?.();
      await load();
    });
  }

  /** Make a room a demo room every seller has. It is a copy: the room stays its seller's. */
  async function share(r: AdminRoom) {
    const name = window.prompt("A name for this demo room (every seller will see it):")?.trim();
    if (!name) return;
    await act(async () => {
      await api.sharePreset(r.id, name);
      onChange?.();
      await load(); // the preset is a room of its own (the admin's): the counts change
    });
  }

  return {
    busy,
    error,
    /** This seller's rooms; null while they load. */
    list: list && list.of === sellerId ? list : null,
    loadError,
    more,
    onlyFixed,
    remove,
    seller: sellers?.find((p) => p.owner_id === sellerId) ?? null,
    sellerId,
    sellers,
    setOnlyFixed,
    share,
    tick,
    ticking,
  };
}
