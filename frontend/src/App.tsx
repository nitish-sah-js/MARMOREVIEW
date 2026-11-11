import { useCallback, useEffect, useState } from "react";
import { api, type Marble, type Room, type Scan, type ScanSurface } from "./api";
import { OwnTileForm } from "./components/OwnTileForm";
import { Catalogue, type Kind } from "./pages/Catalogue";
import { parseRoomLink, RoomView, type StoredLayer } from "./pages/RoomView";
import { ShopUpload } from "./pages/ShopUpload";
import { Visualize } from "./pages/Visualize";
import { sessionId } from "./session";

/** The shop's catalogue page lives at #shop; customers never see it (or other customers' tiles). */
const isShopUrl = () => window.location.hash === "#shop";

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
  useEffect(() => {
    const onHash = () => setShop(isShopUrl());
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  }, []);

  useEffect(() => {
    const link = parseRoomLink(window.location.hash);
    if (!link) return;
    Promise.all([api.getRoom(link.id), api.listMarbles(sessionId())]).then(
      ([room, mine]) => {
        setProducts(mine);
        const first = link.layers.map((l) => ({ l, p: mine.find((m) => m.id === l.p) })).find((x) => x.p);
        const product = first?.p ?? mine[0];
        if (!product) return;
        setRestore({ room, layers: link.layers });
        setPicked({ product, kind: link.kind ?? (first ? first.l.k : (product.surfaces[0] as Kind)) });
        setBrowsing(false);
      },
      () => {
        setError("This room link no longer works. Pick a tile and upload the photo again.");
        window.history.replaceState(null, "", window.location.pathname + window.location.search);
      },
    );
  }, []);

  function pick(product: Marble, kind: Kind) {
    setFixing(null);
    setPicked({ product, kind });
    setBrowsing(false);
  }

  return (
    <>
      <header className="topbar">
        <span className="brand">Marble Visualizer</span>
        {shop && (
          <>
            <span className="hint">Shop catalog</span>
            <a href="#">Customer view</a>
          </>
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
