import { useCallback, useEffect, type Dispatch } from "react";

import { api, type Kind } from "../api";
import { parseRoomLink, parseTileLink, pickRestore, type RoomLink } from "../lib/restore";
import { pageOf, type ShellAction } from "../lib/shell";
import type { Catalogue } from "./useCatalogue";

/**
 * Follows the address: the page it names, and the room (`#room=...`) or the tile
 * (`#tile=...`) it points at, when the app starts and whenever the hash changes (a
 * pasted room link opens its room, not only the page).
 */
export function useLinks(catalogue: Catalogue, dispatch: Dispatch<ShellAction>): void {
  const { add, replace, setError } = catalogue;

  /** Reopen the room a link points at, with a tile that fits it. */
  const restoreRoom = useCallback(
    (link: RoomLink) => {
      Promise.all([api.getRoom(link.id), api.listMarbles()]).then(
        ([room, mine]) => {
          replace(mine);
          const choice = pickRestore(mine, link);
          if (!choice.product || !choice.kind) {
            setError("This room link needs a tile we can't see. Pick a tile and upload the photo again.");
            return;
          }
          dispatch({ type: "restore", room, layers: choice.layers, product: choice.product, kind: choice.kind });
        },
        () => {
          setError("This room link no longer works. Pick a tile and upload the photo again.");
          window.history.replaceState(null, "", window.location.pathname + window.location.search);
        },
      );
    },
    [dispatch, replace, setError],
  );

  /** Open a tile in the room view: the seller's own "see it in a room". */
  const openTile = useCallback(
    (id: string, kind: Kind | null) => {
      api.getMarble(id).then(
        (m) => {
          add(m);
          dispatch({
            type: "openTile",
            product: m,
            kind: kind && m.surfaces.includes(kind) ? kind : (m.surfaces[0] as Kind),
          });
        },
        () => setError("That tile is not in the catalog any more."),
      );
    },
    [add, dispatch, setError],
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
    follow(window.location.hash);
  }, [follow]);

  useEffect(() => {
    const onHash = () => {
      dispatch({ type: "page", page: pageOf(window.location.hash) });
      follow(window.location.hash);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [dispatch, follow]);
}
