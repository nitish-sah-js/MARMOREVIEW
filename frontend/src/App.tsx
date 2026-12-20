import { useCallback, useEffect, useReducer, useRef } from "react";

import type { Kind, Marble } from "./api";
import { useAuth } from "./auth";
import { TopBar } from "./components/TopBar";
import { useCatalogue } from "./hooks/useCatalogue";
import { useHash } from "./hooks/useHash";
import { useLinks } from "./hooks/useLinks";
import { parsePhoneLink } from "./lib/phoneUpload";
import { initialShell, isHome, shellReducer } from "./lib/shell";
import { Admin } from "./pages/Admin";
import { Catalogue } from "./pages/Catalogue";
import { Home } from "./pages/Home";
import { Landing } from "./pages/Landing";
import { Login } from "./pages/Login";
import { PhoneUpload } from "./pages/PhoneUpload";
import { RoomView } from "./pages/RoomView";
import { SellerConsole } from "./pages/SellerConsole";
import { Visualize } from "./pages/Visualize";
import { ErrorNote } from "./components/ErrorNote";

/**
 * The app: which page is shown and what it is shown with. Its state is one reducer
 * (`lib/shell.ts`), the catalogue is a hook that follows who is signed in
 * (`hooks/useCatalogue.ts`), and the address is followed by another (`hooks/useLinks.ts`).
 *
 * Everything needs an account (a seller's, or the admin's): without one, the bare
 * address is the home page (`pages/Landing.tsx`) and every other address is the sign-in
 * page. The one exception is the phone that scanned a computer's QR (`pages/PhoneUpload.tsx`).
 */
export function App() {
  const { user, loading } = useAuth();
  const hash = useHash();
  const [shell, dispatch] = useReducer(shellReducer, window.location.hash, initialShell);
  const { page, catalogueKind, picked, browsing, home, start, fixing, scanPatch, restore } = shell;
  const catalogue = useCatalogue(user?.id);
  const { products, error, refresh, setNotice } = catalogue;
  useLinks(catalogue, dispatch, !!user);

  // Somebody else signed in, or out: the room view was the last person's, so it starts
  // clean (the catalogue follows by itself, `useCatalogue`). The first answer of who is
  // signed in is not a change.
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
  /** Signed in at the sign-in address: on to the products. */
  const leaveLogin = () => {
    window.location.hash = "";
    dispatch({ type: "page", page: "customer" });
  };

  // what the QR opens on a phone: its code is all it needs, signed in or not
  const phoneCode = parsePhoneLink(hash);
  if (phoneCode !== null) return <PhoneUpload key={phoneCode} code={phoneCode} />;

  if (!user) {
    // the home page owns its whole screen (its own bar); while the first answer of who is
    // signed in is awaited the page is blank, as the sign-in page is
    if (isHome(hash)) return loading ? null : <Landing />;
    // the sign-in page has its own screen (and its own logo), no top bar
    return loading ? null : <Login onDone={page === "login" ? leaveLogin : () => undefined} />;
  }

  // the first screen is the whole page, edge to edge, and slides under the bar
  const onFirstScreen = page === "customer" && browsing && home && !fixing;
  return (
    <>
      <TopBar page={page} user={user} onHome={() => dispatch({ type: "home" })} />
      <main className={onFirstScreen ? "home-main" : undefined}>
        <ErrorNote message={error} />
        {page === "login" && <Login onDone={leaveLogin} />}
        {page === "seller" && <SellerConsole onChange={refresh} />}
        {page === "admin" && user.role === "admin" && <Admin onRoomDeleted={roomDeleted} onChange={refresh} />}
        {page === "admin" && user.role !== "admin" && <p className="error">That page is for the admin only.</p>}
        {/* The room view's side stays mounted while hidden, so the room survives a visit to the seller's page. */}
        <div hidden={page !== "customer"}>
          {picked && (
            <div hidden={browsing || !!fixing}>
              {/* The room view keeps its room in its own state, so a link to another room
                  starts a new one: `restore.n` is its key. */}
              <RoomView
                key={restore?.n ?? 0}
                products={products}
                initial={picked}
                restore={restore}
                scanPatch={scanPatch}
                start={start}
                onFix={(room, surface, kind) => dispatch({ type: "fix", room, surface, kind })}
                onBack={() => dispatch({ type: "browse" })}
                onChangeRoom={() => dispatch({ type: "home" })}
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
                marbles={products}
                room={fixing.room}
                kind={fixing.kind}
                replaces={fixing.surface?.id}
                cladInitially={!!fixing.surface?.group}
                onDone={(scan) => dispatch({ type: "fixDone", scan, roomId: fixing.room.id, kind: fixing.kind, replaced: fixing.surface?.id })}
              />
            </>
          )}
          {browsing && !fixing && home && (
            <Home
              products={products}
              visible={page === "customer"}
              onStart={(file, product, kind) => {
                setNotice(null);
                dispatch({ type: "startRoom", file, product, kind });
              }}
              onBrowse={() => dispatch({ type: "browse" })}
            />
          )}
          {browsing && !fixing && !home && (
            <Catalogue
              products={products}
              kind={catalogueKind}
              onKind={(kind) => dispatch({ type: "catalogueKind", kind })}
              onPick={pick}
            />
          )}
        </div>
      </main>
    </>
  );
}
