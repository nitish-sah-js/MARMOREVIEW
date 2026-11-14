import { useCallback, useEffect, useState } from "react";
import { api, type Kind, type Marble, type Room, type Scan, type ScanSurface } from "./api";
import { OwnTileForm } from "./components/OwnTileForm";
import { Catalogue } from "./pages/Catalogue";
import { RoomView } from "./pages/RoomView";
import { ShopUpload } from "./pages/ShopUpload";
import { Visualize } from "./pages/Visualize";
import { parseRoomLink, parseTileLink, pickRestore, type RoomLink, type StoredLayer } from "./restore";
import { sessionId } from "./session";

/** The shop's catalogue page lives at #shop; customers never see it (or other customers' tiles). */
const isShopUrl = () => window.location.hash.startsWith("#shop");

export function App() {
  const [shop, setShop] = useState(isShopUrl);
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
  // A room reopened from its link (#room=…): RoomView starts with it.
  const [restore, setRestore] = useState<{ room: Room; layers: StoredLayer[] } | null>(null);

  const refresh = useCallback(() => {
    api.listMarbles(sessionId()).then(
      (mine) => {
        setProducts(mine);
        setError(null);
      },
      (e: Error) => setError(`Cannot reach the server: ${e.message}`),
    );
  }, []);
  useEffect(refresh, [refresh]);
  /** Reopen the room a link points at, with a tile that fits it. */
  const restoreRoom = useCallback((link: RoomLink) => {
    Promise.all([api.getRoom(link.id), api.listMarbles(sessionId())]).then(
      ([room, mine]) => {
        setProducts(mine);
        const choice = pickRestore(mine, link);
        if (!choice.product || !choice.kind) {
          setError("This room link needs a tile we can't see. Pick a tile and upload the photo again.");
          return;
        }
        setRestore({ room, layers: choice.layers });
        setPicked({ product: choice.product, kind: choice.kind });
        setBrowsing(false);
      },
      () => {
        setError("This room link no longer works. Pick a tile and upload the photo again.");
        window.history.replaceState(null, "", window.location.pathname + window.location.search);
      },
    );
  }, []);

  /** Open a tile in the room view ("#tile=…"): the shop's "see it in a room". */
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
      setShop(isShopUrl());
      // A pasted room link opens its room, not only the shop page.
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

  return (
    <>
      <header className="topbar">
        <span className="brand">Marble Visualizer</span>
        {shop ? (
          <>
            <span className="hint">Shop catalog</span>
            <a href="#">Customer view</a>
          </>
        ) : (
          // The shop's page is at #shop: the icon takes the shopkeeper there.
          <a className="shop-link" href="#shop" title="Shop catalog" aria-label="Shop catalog">
            <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
              <path
                d="M4 4h16l-1.2 4.2a2 2 0 0 1-1.9 1.3H7.1a2 2 0 0 1-1.9-1.3L4 4Zm1 6.5V20h14v-9.5M9.5 20v-5h5v5"
                fill="none"
                stroke="currentColor"
                strokeWidth="1.6"
                strokeLinejoin="round"
              />
            </svg>
          </a>
        )}
      </header>
      <main>
        {error && <p className="error">{error}</p>}
        {shop && <ShopUpload onChange={refresh} />}
        {/* The customer side stays mounted while hidden, so the room survives a visit to #shop. */}
        <div hidden={shop}>
          {picked && (
            <div hidden={browsing || !!fixing}>
              <button className="ghost small back" onClick={() => setBrowsing(true)}>
                ← Back to products
              </button>
              <RoomView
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
