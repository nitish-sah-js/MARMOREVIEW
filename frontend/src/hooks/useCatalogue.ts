import { useCallback, useEffect, useState } from "react";

import { api, type Marble } from "../api";

export interface Catalogue {
  /** The products the signed-in person may use (a visitor: the tiles they uploaded). */
  products: Marble[];
  /** What to tell the person: why a link could not be opened, else what went wrong
   *  reading the catalogue. */
  error: string | null;
  /** Why a link could not be opened (null: nothing to say any more). It is kept apart
   *  from the catalogue's own failure: reading the catalogue again must not wipe it. */
  setNotice: (message: string | null) => void;
  /** Read the catalogue again. */
  refresh: () => void;
  /** A product that is not in the list yet (a tile opened from its link). */
  add: (product: Marble) => void;
  /** The whole list, as just read by somebody else (a room link reads it with the room). */
  replace: (products: Marble[]) => void;
}

/**
 * The catalogue of whoever is signed in. It is read again whenever that changes:
 * read once at the start, a seller who then signed in saw the visitor's empty
 * catalogue, and after signing out the next visitor saw the seller's tiles.
 */
export function useCatalogue(userId: string | undefined): Catalogue {
  const [products, setProducts] = useState<Marble[]>([]);
  const [readError, setReadError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const refresh = useCallback(() => {
    api.listMarbles().then(
      (mine) => {
        setProducts(mine);
        setReadError(null);
      },
      (e: Error) => setReadError(e.message),
    );
  }, []);
  useEffect(refresh, [refresh, userId]);

  const add = useCallback(
    (product: Marble) => setProducts((ps) => (ps.some((p) => p.id === product.id) ? ps : [...ps, product])),
    [],
  );

  return { products, error: notice ?? readError, setNotice, refresh, add, replace: setProducts };
}
