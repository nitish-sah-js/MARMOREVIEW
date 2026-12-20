import { useState } from "react";

import type { Kind, Marble } from "../api";
import { HomePreview } from "../components/HomePreview";
import { PhoneQr } from "../components/PhoneQr";
import { PhotoInput } from "../components/PhotoInput";
import { useDemoRoom } from "../hooks/useDemoRoom";
import { CATEGORIES, demoPhotoUrl, STYLES } from "../lib/demoRooms";
import { touchScreen } from "../lib/touch";

interface Props {
  products: Marble[];
  /** On screen (it stays mounted behind the seller's page). */
  visible: boolean;
  /** A room photo to start from (the seller's own, or a demo room's), with the tile the room starts with. */
  onStart: (file: File, product: Marble, kind: Kind) => void;
  /** To the tiles (the catalogue). */
  onBrowse: () => void;
}

/** The tile a room starts with: the first floor tile, else the first wall tile, else the first countertop.
 *  The room view's tray changes it. */
function startingTile(products: Marble[]): { product: Marble; kind: Kind } | null {
  for (const kind of ["floor", "wall", "countertop"] as Kind[]) {
    const product = products.find((p) => p.surfaces.includes(kind));
    if (product) return { product, kind };
  }
  return null;
}

/** The first screen once signed in: start a room from a photo or from a demo room. */
export function Home({ products, visible, onStart, onBrowse }: Props) {
  const [category, setCategory] = useState(CATEGORIES[0].id);
  const [noTile, setNoTile] = useState(false);

  /** A photo is chosen: the room starts with it, unless there is no tile to lay yet. */
  const begin = (file: File | undefined) => {
    if (!file) return;
    const tile = startingTile(products);
    setNoTile(!tile);
    if (tile) onStart(file, tile.product, tile.kind);
  };
  const demo = useDemoRoom(begin);
  const [onPhone] = useState(touchScreen); // it has a camera of its own: no QR there
  const hasTile = startingTile(products) !== null;
  const shown = CATEGORIES.find((c) => c.id === category) ?? CATEGORIES[0];

  return (
    <div className="home">
      <section className="home-hero">
        <div>
          <h1>
            Let's <em>Transform</em> Your Space
          </h1>
          <div className="home-steps">
            <div className="home-step">
              <span className="ic">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                  <path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z" />
                  <circle cx="12" cy="13" r="4" />
                </svg>
              </span>
              <span>Upload a picture of your room</span>
            </div>
            <button type="button" className="home-step link" onClick={onBrowse}>
              <span className="ic">
                <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
                  <path d="M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z" />
                  <path d="M3.3 7 12 12l8.7-5M12 22V12" />
                </svg>
              </span>
              <span>Try our products in your room</span>
            </button>
          </div>
          <label className="home-upload">
            <PhotoInput hidden onFile={begin} />
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true">
              <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
              <path d="m17 8-5-5-5 5M12 3v12" />
            </svg>
            Upload your room photo
          </label>
          {noTile && (
            <p className="home-note" role="alert">
              Add a tile to <a href="#seller">your catalogue</a> first, then upload your room.
            </p>
          )}
          {onPhone && (
            <label className="home-upload second">
              <PhotoInput hidden capture="environment" onFile={begin} />
              Take a photo
            </label>
          )}
          {/* without a tile a photo could not be laid: the QR waits for one */}
          {!onPhone && hasTile && <PhoneQr active={visible} onPhoto={begin} />}
          {!onPhone && !hasTile && (
            <div className="home-qr">
              <div>
                <b>Uploading from your phone needs a tile first</b>
                <span>
                  Add one to <a href="#seller">your products</a>, then scan the QR here.
                </span>
              </div>
            </div>
          )}
          <div className="home-trust">
            <div>
              <b>160</b>
              <span>demo rooms</span>
            </div>
            <div>
              <b>1,000+</b>
              <span>tiles to try</span>
            </div>
            <div>
              <b>10 sec</b>
              <span>to first preview</span>
            </div>
          </div>
        </div>
        <HomePreview />
      </section>

      <section className="home-demo">
        <h2>No picture? Try our demo rooms instead</h2>
        <p className="dsub">Real rooms, ready to visualize. Pick a space, then apply any tile.</p>
        <div className="home-chips" role="tablist" aria-label="Room types">
          {CATEGORIES.map((c) => (
            <button
              key={c.id}
              type="button"
              role="tab"
              aria-selected={c.id === category}
              className={"chip" + (c.id === category ? " on" : "")}
              onClick={() => setCategory(c.id)}
            >
              {c.name}
              <span className="ct">{c.count}</span>
            </button>
          ))}
        </div>
        <div className="home-cards">
          {shown.photos.map((photo, i) => (
            <button
              key={`${shown.id}-${i}`}
              type="button"
              className="rcard"
              disabled={demo.busy}
              onClick={() => void demo.open(photo)}
            >
              <div className="rimg">
                <img loading="lazy" src={demoPhotoUrl(photo, 800)} alt={`${shown.name} demo ${i + 1}`} />
              </div>
              <div className="rmeta">
                <b>
                  {shown.name} — Demo 0{i + 1}
                </b>
                <span>{STYLES[i]} style</span>
                <div className="use">{demo.opening === photo ? "Opening…" : "Use this room →"}</div>
              </div>
            </button>
          ))}
        </div>
        {demo.error && (
          <p className="home-note" role="alert">
            {demo.error}
          </p>
        )}
      </section>
    </div>
  );
}
