import { useCallback, useEffect, useState } from "react";

import { api, type Marble } from "../api";

export interface Catalogue {
  /** The products the signed-in person may use (a visitor: the tiles they uploaded). */
  products: Marble[];
  /** What went wrong reading them, or reopening a link. */
  error: string | null;
  setError: (message: string | null) => void;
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
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(() => {
    api.listMarbles().then(
      (mine) => {
        setProducts(mine);
        setError(null);
      },
      (e: Error) => setError(e.message),
    );
  }, []);
  useEffect(refresh, [refresh, userId]);

  const add = useCallback(
    (product: Marble) => setProducts((ps) => (ps.some((p) => p.id === product.id) ? ps : [...ps, product])),
    [],
  );

  return { products, error, setError, refresh, add, replace: setProducts };
}
