/**
 * The logic of the admin's Demo rooms page: a photo scanned into a new demo room, what each
 * is called and who has it, and which rooms one seller has.
 */
import { useCallback, useEffect, useRef, useState } from "react";

import { api, type DemoRoom, type Seller } from "../api";
import { prepareRoomUpload } from "../lib/roomUpload";
import { useAsync } from "./useAsync";
import { useQueuePlace } from "./useQueuePlace";

export function useDemoRooms(onRoomDeleted?: (id: string) => void) {
  const [rooms, setRooms] = useState<DemoRoom[] | null>(null);
  const [sellers, setSellers] = useState<Seller[]>([]);
  const [sellerId, setSellerId] = useState<string | null>(null);
  const { busy, error, setError, run } = useAsync();
  const [ticket, setTicket] = useState<string | null>(null);
  const ahead = useQueuePlace(ticket);
  const [scanning, setScanning] = useState(false);
  const latest = useRef<DemoRoom[]>([]); // the rooms as last shown: two changes in a row both count
  const saving = useRef<Promise<unknown>>(Promise.resolve());

  const show = useCallback((next: DemoRoom[]) => {
    latest.current = next;
    setRooms(next);
  }, []);
  const load = useCallback(async () => {
    const lists = await run(() => Promise.all([api.demoRooms(), api.listSellers()]));
    if (!lists) return;
    show(lists[0]);
    setSellers(lists[1].filter((s) => s.role === "seller" && s.is_active)); // the admin has every room
  }, [run, show]);
  useEffect(() => {
    void load();
  }, [load]);

  /** Show a change at once and send it after the ones before it: each request says the whole of what
   *  it changes, so the last must arrive last. When one fails, the page shows what the server has. */
  function change(next: DemoRoom[], send: () => Promise<unknown>) {
    setError(null);
    show(next);
    saving.current = saving.current.then(() =>
      send().catch(async (e: Error) => {
        await load();
        setError(e.message);
      }),
    );
  }

  /** A photo becomes a scanned room that nobody has yet: it is checked, then given. */
  async function add(file: File | undefined) {
    if (!file || scanning) return;
    setScanning(true);
    await run(async () => {
      const { form, ticket: mine } = await prepareRoomUpload(file);
      setTicket(mine);
      const room = await api.createRoom(form);
      const added = await api.saveDemoRoom(room.id, { name: "New room", category: "", everyone: false });
      show([added, ...latest.current]);
    }, "That photo could not be used.");
    setTicket(null);
    setScanning(false);
  }

  /** Its name, its kind of room, or whether every seller has it. */
  function save(id: string, said: Partial<Pick<DemoRoom, "name" | "category" | "everyone">>) {
    const room = latest.current.find((r) => r.id === id);
    if (!room) return;
    const { name, category, everyone } = { ...room, ...said };
    change(
      latest.current.map((r) => (r.id === id ? { ...r, name, category, everyone } : r)),
      () => api.saveDemoRoom(id, { name, category, everyone }),
    );
  }

  async function remove(room: DemoRoom) {
    if (!window.confirm(`Delete "${room.name}"? No seller can start from it any more. The rooms they already made from it stay.`)) return;
    const done = await run(() => api.deleteRoom(room.id));
    if (!done) return;
    show(latest.current.filter((r) => r.id !== room.id));
    onRoomDeleted?.(room.id);
  }

  /** This seller has exactly these rooms (and the ones every seller has). */
  function give(to: string, ids: string[]) {
    change(
      latest.current.map((r) => {
        const others = r.sellers.filter((s) => s !== to);
        return { ...r, sellers: ids.includes(r.id) ? [...others, to] : others };
      }),
      () => api.giveDemoRooms(to, ids),
    );
  }

  const seller = sellers.find((s) => s.id === sellerId) ?? sellers[0] ?? null;
  return { rooms, sellers, seller, setSellerId, busy, error, scanning, ahead, add, save, remove, give };
}
