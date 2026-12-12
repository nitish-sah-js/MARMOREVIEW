import { useCallback, useEffect, useMemo, useReducer, useRef } from "react";

import type { Kind, Marble } from "./api";
import { useAuth } from "./auth";
import { OwnTileForm } from "./components/OwnTileForm";
import { TopBar } from "./components/TopBar";
import { useCatalogue } from "./hooks/useCatalogue";
import { useLinks } from "./hooks/useLinks";
import { initialShell, shellReducer } from "./lib/shell";
import { Admin } from "./pages/Admin";
import { Catalogue } from "./pages/Catalogue";
import { Login } from "./pages/Login";
import { RoomView } from "./pages/RoomView";
import { SellerConsole } from "./pages/SellerConsole";
import { Visualize } from "./pages/Visualize";
import { ErrorNote } from "./components/ErrorNote";

/**
 * The app: which page is shown and what it is shown with. Its state is one reducer
 * (`lib/shell.ts`), the catalogue is a hook that follows who is signed in
 * (`hooks/useCatalogue.ts`), and the address is followed by another (`hooks/useLinks.ts`).
 */
export function App() {
  const { user, loading } = useAuth();
  const [shell, dispatch] = useReducer(shellReducer, window.location.hash, initialShell);
  const { page, catalogueKind, ownTile, picked, browsing, fixing, scanPatch, restore, shared } = shell;
  const catalogue = useCatalogue(user?.id);
  const { products, error, refresh, setNotice } = catalogue;
  useLinks(catalogue, dispatch);
  /** What the room view and its editor may lay: the person's own, and what a seller's
   *  share link shows on the room open (only there: the catalogue is the person's own). */
  const roomProducts = useMemo(
    () => (shared.length ? [...products, ...shared.filter((s) => !products.some((p) => p.id === s.id))] : products),
    [products, shared],
  );

  // Somebody else signed in, or out: the customer side was the last person's, so it starts
  // clean (the catalogue follows by itself, `useCatalogue`). The first answer of who is
  // signed in is not a change: a room opened from a link while it was asked stays.
  const who = loading ? undefined : (user?.id ?? null);
  const lastWho = useRef<string | null | undefined>(undefined);
  useEffect(() => {
    if (who === undefined) return;
    if (lastWho.current !== undefined && lastWho.current !== who) {
      setNotice(null);
      dispatch({ type: "signedInChanged" });
    }
    lastWho.current = who;
  }, [who, setNotice]);

  const pick = useCallback(
    (product: Marble, kind: Kind) => {
      setNotice(null); // a link that could not be opened said "pick a tile": one is picked
      dispatch({ type: "pick", product, kind });
    },
    [setNotice],
  );
  /** A room the admin deleted: if it is the one open in the room view, close it. */
  const roomDeleted = useCallback((id: string) => dispatch({ type: "roomDeleted", id }), []);

  /** The seller and the admin pages need an account; without one, the sign-in page. */
  const needsAccount = page === "seller" || page === "admin";
  if (needsAccount && !loading && !user) {
    return (
      <>
        <TopBar page={page} user={user} />
        <main>
          {/* signed in: the page that was asked for (the address still says which) */}
          <Login onDone={() => undefined} />
        </main>
      </>
    );
  }

  return (
    <>
      <TopBar page={page} user={user} />
      <main>
        <ErrorNote message={error} />
        {page === "login" && (
          <Login
            onDone={() => {
              window.location.hash = "";
              dispatch({ type: "page", page: "customer" });
            }}
          />
        )}
        {page === "seller" && user && <SellerConsole onChange={refresh} />}
        {page === "admin" && user?.role === "admin" && <Admin onRoomDeleted={roomDeleted} onChange={refresh} />}
        {page === "admin" && user && user.role !== "admin" && (
          <p className="error">That page is for the admin only.</p>
        )}
        {/* The customer side stays mounted while hidden, so the room survives a visit to the seller's page. */}
        <div hidden={page !== "customer"}>
          {picked && (
            <div hidden={browsing || !!fixing}>
              <button className="ghost small back" onClick={() => dispatch({ type: "browse" })}>
                ← Back to products
              </button>
              {/* The room view keeps its room in its own state, so a link to another room
                  starts a new one: `restore.n` is its key. */}
              <RoomView
                key={restore?.n ?? 0}
                products={roomProducts}
                initial={picked}
                restore={restore}
                scanPatch={scanPatch}
                onFix={(room, surface, kind) => dispatch({ type: "fix", room, surface, kind })}
              />
            </div>
          )}
          {fixing && (
            <>
              <button className="ghost small back" onClick={() => dispatch({ type: "fixCancel" })}>
                ← Back to my room
              </button>
              <Visualize
                key={fixing.room.id + (fixing.surface?.id ?? "")}
                marbles={roomProducts}
                room={fixing.room}
                kind={fixing.kind}
                replaces={fixing.surface?.id}
                cladInitially={!!fixing.surface?.group}
                onDone={(scan) => dispatch({ type: "fixDone", scan, roomId: fixing.room.id, kind: fixing.kind })}
              />
            </>
          )}
          {browsing && !fixing && (ownTile ? (
            <OwnTileForm
              onCancel={() => dispatch({ type: "ownTile", open: false })}
              onAdded={(m) => {
                dispatch({ type: "ownTile", open: false });
                refresh();
                pick(m, m.surfaces[0] as Kind);
              }}
            />
          ) : (
            <Catalogue
              products={products}
              kind={catalogueKind}
              onKind={(kind) => dispatch({ type: "catalogueKind", kind })}
              onPick={pick}
              onOwnTile={() => dispatch({ type: "ownTile", open: true })}
            />
          ))}
        </div>
      </main>
    </>
  );
}
