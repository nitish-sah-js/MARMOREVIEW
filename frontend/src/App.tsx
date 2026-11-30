import { useCallback, useEffect, useState } from "react";
import { api, type Kind, type Marble, type Room, type Scan, type ScanSurface } from "./api";
import { useAuth } from "./auth";
import { OwnTileForm } from "./components/OwnTileForm";
import { Catalogue } from "./pages/Catalogue";
import { Admin } from "./pages/Admin";
import { Login } from "./pages/Login";
import { RoomView } from "./pages/RoomView";
import { SellerConsole } from "./pages/SellerConsole";
import { Visualize } from "./pages/Visualize";
import { parseRoomLink, parseTileLink, pickRestore, type RoomLink, type StoredLayer } from "./restore";

/** The pages, by their hash: the seller's own console, the admin's, and the
 *  sign-in page. The customer's page is the one without a hash. */
const isSellerUrl = () => window.location.hash.startsWith("#seller");
const isAdminUrl = () => window.location.hash.startsWith("#admin");
const isLoginUrl = () => window.location.hash.startsWith("#login");

export function App() {
  const { user, loading } = useAuth();
  const [page, setPage] = useState<"customer" | "seller" | "admin" | "login">(
    isAdminUrl() ? "admin" : isSellerUrl() ? "seller" : isLoginUrl() ? "login" : "customer",
  );
  const [products, setProducts] = useState<Marble[]>([]);
  const [catalogueKind, setCatalogueKind] = useState<Kind>("floor");
  const [ownTile, setOwnTile] = useState(false);
  // The latest pick. RoomView stays mounted once there is one, so the room survives
  // "Back to products"; only "New photo" changes the room.
  const [picked, setPicked] = useState<{ product: Marble; kind: Kind } | null>(null);
  const [browsing, setBrowsing] = useState(true);
  // "Fix a surface": the manual editor, opened from the room result.
  const [fixing, setFixing] = useState<{ room: Room; surface?: ScanSurface; kind: Kind } | null>(null);
  const [scanPatch, setScanPatch] = useState<{ roomId: string; scan: Scan; kind: Kind; n: number } | null>(null);
  const [error, setError] = useState<string | null>(null);
  // A room reopened from its link (#room=…): RoomView starts with it. RoomView keeps
  // its room in its own state (it stays mounted so the room survives a visit to the
  // catalogue), so a link to *another* room must start a new RoomView (`n` is its
  // key): fed to the one already there, the new room was ignored and the page went on
  // showing the room opened before.
  const [restore, setRestore] = useState<{ room: Room; layers: StoredLayer[]; n: number } | null>(null);

  const refresh = useCallback(() => {
    api.listMarbles().then(
      (mine) => {
        setProducts(mine);
        setError(null);
      },
      (e: Error) => setError(`Cannot reach the server: ${e.message}`),
    );
  }, []);
  // The catalogue is the signed-in person's: read again whenever who that is changes
  // (read once at the start, a seller who then signed in saw the visitor's empty
  // catalogue, and after signing out the next visitor saw the seller's tiles).
  useEffect(refresh, [refresh, user?.id]);

  /** Reopen the room a link points at, with a tile that fits it. */
  const restoreRoom = useCallback((link: RoomLink) => {
    Promise.all([api.getRoom(link.id), api.listMarbles()]).then(
      ([room, mine]) => {
        setProducts(mine);
        const choice = pickRestore(mine, link);
        if (!choice.product || !choice.kind) {
          setError("This room link needs a tile we can't see. Pick a tile and upload the photo again.");
          return;
        }
        setFixing(null); // an editor open on the room shown before belongs to that room
        setOwnTile(false);
        setRestore((r) => ({ room, layers: choice.layers, n: (r?.n ?? 0) + 1 }));
        setPicked({ product: choice.product, kind: choice.kind });
        setBrowsing(false);
      },
      () => {
        setError("This room link no longer works. Pick a tile and upload the photo again.");
        window.history.replaceState(null, "", window.location.pathname + window.location.search);
      },
    );
  }, []);

  /** Open a tile in the room view ("#tile=…"): the seller's own "see it in a room". */
  const openTile = useCallback((id: string, kind: Kind | null) => {
    api.getMarble(id).then(
      (m) => {
        setProducts((ps) => (ps.some((p) => p.id === m.id) ? ps : [...ps, m]));
        setFixing(null);
        setOwnTile(false);
        setPicked({ product: m, kind: kind && m.surfaces.includes(kind) ? kind : (m.surfaces[0] as Kind) });
        setBrowsing(false);
      },
      () => setError("That tile is not in the catalog any more."),
    );
  }, []);

  useEffect(() => {
    const link = parseRoomLink(window.location.hash);
    if (link) {
      restoreRoom(link);
      return;
    }
    const tile = parseTileLink(window.location.hash);
    if (tile) openTile(tile.id, tile.kind);
  }, [restoreRoom, openTile]);

  useEffect(() => {
    const onHash = () => {
      setPage(isAdminUrl() ? "admin" : isSellerUrl() ? "seller" : isLoginUrl() ? "login" : "customer");
      // A pasted room link opens its room, not only the seller's page.
      const link = parseRoomLink(window.location.hash);
      if (link) {
        restoreRoom(link);
        return;
      }
      const tile = parseTileLink(window.location.hash);
      if (tile) openTile(tile.id, tile.kind);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, [restoreRoom, openTile]);

  function pick(product: Marble, kind: Kind) {
    setFixing(null);
    setPicked({ product, kind });
    setBrowsing(false);
  }

  /** A room the admin deleted: if it is the one open in the room view, close it. */
  const roomDeleted = useCallback((id: string) => {
    setFixing((f) => (f?.room.id === id ? null : f));
    setRestore((r) => {
      if (r?.room.id !== id) return r;
      setPicked(null);
      setBrowsing(true);
      return null;
    });
  }, []);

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
        {error && <p className="error">{error}</p>}
        {page === "login" && <Login onDone={() => { window.location.hash = ""; setPage("customer"); }} />}
        {page === "seller" && user && <SellerConsole onChange={refresh} />}
        {page === "admin" && user?.role === "admin" && <Admin onRoomDeleted={roomDeleted} onChange={refresh} />}
        {page === "admin" && user && user.role !== "admin" && (
          <p className="error">That page is for the admin only.</p>
        )}
        {/* The customer side stays mounted while hidden, so the room survives a visit to the seller's page. */}
        <div hidden={page !== "customer"}>
          {picked && (
            <div hidden={browsing || !!fixing}>
              <button className="ghost small back" onClick={() => setBrowsing(true)}>
                ← Back to products
              </button>
              <RoomView
                key={restore?.n ?? 0}
                products={products}
                initial={picked}
                restore={restore}
                scanPatch={scanPatch}
                onFix={(room, surface, kind) => setFixing({ room, surface, kind })}
              />
            </div>
          )}
          {fixing && (
            <>
              <button className="ghost small back" onClick={() => setFixing(null)}>
                ← Back to my room
              </button>
              <Visualize
                key={fixing.room.id + (fixing.surface?.id ?? "")}
                marbles={products}
                room={fixing.room}
                kind={fixing.kind}
                replaces={fixing.surface?.id}
                cladInitially={!!fixing.surface?.group}
                onDone={(scan) => {
                  setScanPatch((p) => ({ roomId: fixing.room.id, scan, kind: fixing.kind, n: (p?.n ?? 0) + 1 }));
                  setFixing(null);
                }}
              />
            </>
          )}
          {browsing && !fixing && (ownTile ? (
            <OwnTileForm
              onCancel={() => setOwnTile(false)}
              onAdded={(m) => {
                setOwnTile(false);
                refresh();
                pick(m, m.surfaces[0] as Kind);
              }}
            />
          ) : (
            <Catalogue
              products={products}
              kind={catalogueKind}
              onKind={setCatalogueKind}
              onPick={pick}
              onOwnTile={() => setOwnTile(true)}
            />
          ))}
        </div>
      </main>
    </>
  );
}

/** The bar at the top: the customer page, the seller's console, the admin's, and
 *  the way in and out. */
function TopBar({ page, user }: { page: string; user: { email: string; role: string } | null }) {
  const { logout } = useAuth();
  const signOut = async () => {
    try {
      await logout();
    } finally {
      window.location.hash = ""; // back to the customer page
    }
  };
  return (
    <header className="topbar">
      <span className="brand">Marble Visualizer</span>
      {page === "seller" ? (
        <>
          <span className="hint">Your catalogue</span>
          <a href="#">Customer view</a>
        </>
      ) : page === "admin" ? (
        <>
          <span className="hint">Admin</span>
          <a href="#seller">Seller page</a>
        </>
      ) : user ? (
        <>
          <span className="hint">{user.email}</span>
          <a href="#seller">Your catalogue</a>
          {user.role === "admin" && <a href="#admin">Admin</a>}
        </>
      ) : (
        <a className="shop-link" href="#login" title="Sign in" aria-label="Sign in">
          Sign in
        </a>
      )}
      {user && (
        <button className="topbar-signout" type="button" onClick={() => void signOut()}>
          Sign out
        </button>
      )}
    </header>
  );
}
