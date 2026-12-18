import { useCallback, useEffect, type Dispatch } from "react";

import { api, type Kind, type Marble } from "../api";
import { parseRoomLink, parseTileLink, pickRestore, type RestoreChoice, type RoomLink } from "../lib/restore";
import { pageOf, type ShellAction } from "../lib/shell";
import type { Catalogue } from "./useCatalogue";

/** Every seller's products, for the admin; nothing for anybody else (asked only when a
 *  room link found no tile among the person's own). */
function everySellers(): Promise<Marble[]> {
  return api
    .me()
    .then((who) => (who.role === "admin" ? api.listAllMarbles() : []))
    .catch(() => []);
}

/**
 * Follows the address: the page it names, and the room (`#room=...`) or the tile
 * (`#tile=...`) it points at, when the app starts and whenever the hash changes (a
 * pasted room link opens its room, not only the page).
 *
 * A room or a tile is opened for a signed-in person only (`signedIn`): the server shows
 * nobody else a product. The link a visitor arrived with stays in the address, and is
 * followed once they have signed in.
 */
export function useLinks(catalogue: Catalogue, dispatch: Dispatch<ShellAction>, signedIn: boolean): void {
  const { add, replace, setNotice } = catalogue;

  /** Reopen the room a link points at, with a tile that fits it. */
  const restoreRoom = useCallback(
    (link: RoomLink) => {
      Promise.all([api.getRoom(link.id), api.listMarbles()]).then(
        ([room, mine]) => {
          replace(mine);
          const open = (choice: RestoreChoice) => {
            if (!choice.product || !choice.kind) return false;
            setNotice(null);
            dispatch({
              type: "restore", room, layers: choice.layers, skirting: link.skirting, product: choice.product, kind: choice.kind,
            });
            return true;
          };
          if (open(pickRestore(mine, link))) return;
          // The admin may lay any seller's product ("Open" on a room of the admin's page):
          // with none of their own that fits, one of those, and the ones the link names.
          everySellers().then((all) => {
            const choice = pickRestore(all, link);
            for (const p of all) if (p.id === choice.product?.id || link.layers.some((l) => l.p === p.id)) add(p);
            if (!open(choice)) {
              setNotice("This room link needs a tile we can't see. Pick a tile and upload the photo again.");
              dispatch({ type: "tiles" });
            }
          });
        },
        () => {
          setNotice("This room link no longer works. Pick a tile and upload the photo again.");
          dispatch({ type: "tiles" });
          window.history.replaceState(null, "", window.location.pathname + window.location.search);
        },
      );
    },
    [add, dispatch, replace, setNotice],
  );

  /** Open a tile in the room view: the seller's own "see it in a room". */
  const openTile = useCallback(
    (id: string, kind: Kind | null) => {
      api.getMarble(id).then(
        (m) => {
          add(m);
          setNotice(null);
          dispatch({
            type: "openTile",
            product: m,
            kind: kind && m.surfaces.includes(kind) ? kind : (m.surfaces[0] as Kind),
          });
        },
        () => {
          setNotice("That tile is not in the catalog any more.");
          dispatch({ type: "tiles" });
        },
      );
    },
    [add, dispatch, setNotice],
  );

  const follow = useCallback(
    (hash: string) => {
      const link = parseRoomLink(hash);
      if (link) {
        restoreRoom(link);
        return;
      }
      const tile = parseTileLink(hash);
      if (tile) openTile(tile.id, tile.kind);
    },
    [restoreRoom, openTile],
  );

  useEffect(() => {
    if (signedIn) follow(window.location.hash);
  }, [follow, signedIn]);

  useEffect(() => {
    const onHash = () => {
      dispatch({ type: "page", page: pageOf(window.location.hash) });
      setNotice(null); // what was said about the address before is not about this one
      if (signedIn) follow(window.location.hash);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [dispatch, follow, setNotice, signedIn]);
}
