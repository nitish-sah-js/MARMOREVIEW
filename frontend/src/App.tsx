import { useCallback, useEffect, useReducer, useRef } from "react";

import type { Kind, Marble, Room } from "./api";
import { useAuth } from "./auth";
import { TopBar } from "./components/TopBar";
import { useCatalogue } from "./hooks/useCatalogue";
import { useGuestRoom } from "./hooks/useGuestRoom";
import { useHash } from "./hooks/useHash";
import { useLinks } from "./hooks/useLinks";
import { parsePhoneLink } from "./lib/phoneUpload";
import { roomLink } from "./lib/restore";
import { initialShell, isHome, shellReducer } from "./lib/shell";
import { startingTile } from "./lib/startingTile";
import { Admin } from "./pages/Admin";
import { Catalogue } from "./pages/Catalogue";
import { DemoRooms } from "./pages/DemoRooms";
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
 * page. The one exception is the phone that scanned a computer's QR (`pages/PhoneUpload.tsx`):
 * it is a guest of that seller, with their tiles and the room view, and nothing of the account.
 */
export function App() {
  const { user, loading } = useAuth();
  const hash = useHash();
  const [shell, dispatch] = useReducer(shellReducer, window.location.hash, initialShell);
  const { catalogueKind, picked, browsing, home, start, fixing, scanPatch, restore } = shell;
  const guest = user?.role === "guest";
  const page = guest && shell.page !== "login" ? "customer" : shell.page; // the other pages are an account's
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

  // what the QR opens on a phone: its code is all it needs, signed in or not
  const phoneCode = parsePhoneLink(hash);
  // the photo that phone sent: wherever it went meanwhile, its room is one tap away
  const guestRoom = useGuestRoom(guest && phoneCode === null && browsing ? user.id : null);
  const shownRoom = useRef<string | null>(null); // the room open in the room view
  const roomShown = useCallback((id: string | null) => void (shownRoom.current = id), []);

  const pick = useCallback(
    (product: Marble, kind: Kind) => {
      setNotice(null); // a link that could not be opened said "pick a tile": one is picked
      if (guestRoom && !picked) {
        window.location.hash = roomLink(guestRoom.id, kind, [{ k: kind, p: product.id, t: "all" }]);
        return;
      }
      dispatch({ type: "pick", product, kind });
    },
    [setNotice, guestRoom, picked],
  );
  /** A room the admin deleted: if it is the one open in the room view, close it. */
  const roomDeleted = useCallback((id: string) => dispatch({ type: "roomDeleted", id }), []);
  /** Open a room that is there already (a demo room's copy, the phone's own): by its link, which a
   *  reload opens again, with the first tile that fits it. */
  const openRoom = (room: Room) => {
    window.location.hash = roomLink(room.id, startingTile(products, room)?.kind ?? "floor", []);
  };
  /** Back to the phone's own room: as it was left, if it is still open. */
  const backToMyRoom = () => {
    if (!guestRoom) return;
    if (picked && shownRoom.current === guestRoom.id) dispatch({ type: "room" });
    else openRoom(guestRoom);
  };
  /** Signed in at the sign-in address: on to the products. */
  const leaveLogin = () => {
    window.location.hash = "";
    dispatch({ type: "page", page: "customer" });
  };

  if (phoneCode !== null) return (
    <PhoneUpload key={phoneCode} code={phoneCode} onVisualize={(room) => (room ? openRoom(room) : void (window.location.hash = ""))} />
  );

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
        {page === "demo-rooms" && user.role === "admin" && <DemoRooms onRoomDeleted={roomDeleted} />}
        {(page === "admin" || page === "demo-rooms") && user.role !== "admin" && <p className="error">That page is for the admin only.</p>}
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
                onRoom={roomShown}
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
              who={user.role}
              onStart={(file, product, kind, visit) => {
                setNotice(null);
                dispatch({ type: "startRoom", file, product, kind, visit });
              }}
              myRoom={guestRoom}
              onMyRoom={backToMyRoom}
              onOpenRoom={openRoom}
              onBrowse={() => dispatch({ type: "browse" })}
            />
          )}
          {browsing && !fixing && !home && (
            <Catalogue
              products={products}
              kind={catalogueKind}
              onKind={(kind) => dispatch({ type: "catalogueKind", kind })}
              onPick={pick}
              guest={guest}
            />
          )}
        </div>
      </main>
    </>
  );
}
