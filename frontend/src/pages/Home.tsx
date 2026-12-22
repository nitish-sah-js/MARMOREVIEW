import { useState } from "react";

import type { Kind, Marble, Room, User } from "../api";
import { HomePreview } from "../components/HomePreview";
import { PhoneQr } from "../components/PhoneQr";
import { PhotoInput } from "../components/PhotoInput";
import { usePresets } from "../hooks/usePresets";
import { demoTabs } from "../lib/demoRooms";
import { startingTile } from "../lib/startingTile";
import { touchScreen } from "../lib/touch";

interface Props {
  products: Marble[];
  /** On screen (it stays mounted behind the seller's page). */
  visible: boolean;
  who: User["role"];
  /** A room photo to start from, with the tile the room starts with (and the phone it came from). */
  onStart: (file: File, product: Marble, kind: Kind, visit?: string) => void;
  /** On a phone that sent a photo: that photo's room, and the way to it. */
  myRoom?: Room | null;
  onMyRoom?: () => void;
  /** A demo room was picked: this is the person's own copy of it. */
  onOpenRoom: (room: Room) => void;
  /** To the tiles (the catalogue). */
  onBrowse: () => void;
}

/** The first screen once signed in: start a room from a photo, or from one of the admin's demo rooms
 *  (scanned and corrected already, so it opens at once). */
export function Home({ products, visible, who, onStart, myRoom, onMyRoom, onOpenRoom, onBrowse }: Props) {
  const [category, setCategory] = useState("All");
  const [noTile, setNoTile] = useState(false);
  const guest = who === "guest";

  /** A photo is chosen: the room starts with it, unless there is no tile to lay yet. */
  const begin = (file: File | undefined, visit?: string) => {
    if (!file) return;
    const tile = startingTile(products);
    setNoTile(!tile);
    if (tile) onStart(file, tile.product, tile.kind, visit);
  };
  const demo = usePresets(visible, onOpenRoom);
  const [onPhone] = useState(touchScreen); // it has a camera of its own: no QR there
  const hasTile = startingTile(products) !== null;
  const tabs = demoTabs(demo.presets);
  const shown = tabs.find((t) => t.name === category) ?? tabs[0];
  const demoCount = tabs[0].rooms.length;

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
          {myRoom && (
            <button type="button" className="home-upload" onClick={onMyRoom}>
              Continue with your room
            </button>
          )}
          <label className={"home-upload" + (myRoom ? " second" : "")}>
            <PhotoInput hidden onFile={(f) => begin(f)} />
            <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" aria-hidden="true">
              <path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" />
              <path d="m17 8-5-5-5 5M12 3v12" />
            </svg>
            {myRoom ? "Upload another photo" : "Upload your room photo"}
          </label>
          {noTile && (
            <p className="home-note" role="alert">
              {guest ? (
                "There are no tiles here yet."
              ) : (
                <>
                  Add a tile to <a href="#seller">your catalogue</a> first, then choose a room.
                </>
              )}
            </p>
          )}
          {onPhone && (
            <label className="home-upload second">
              <PhotoInput hidden capture="environment" onFile={(f) => begin(f)} />
              Take a photo
            </label>
          )}
          {/* without a tile a photo could not be laid: the QR waits for one */}
          {!onPhone && !guest && hasTile && <PhoneQr active={visible} onPhoto={begin} />}
          {!onPhone && !guest && !hasTile && (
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
            {demoCount > 0 && (
              <div>
                <b>{demoCount}</b>
                <span>demo room{demoCount === 1 ? "" : "s"}</span>
              </div>
            )}
            {products.length > 0 && (
              <div>
                <b>{products.length}</b>
                <span>tile{products.length === 1 ? "" : "s"} to try</span>
              </div>
            )}
          </div>
        </div>
        <HomePreview />
      </section>

      {(demoCount > 0 || !guest) && (
        <section className="home-demo">
          <h2>No picture? Try our demo rooms instead</h2>
          {demoCount > 0 ? (
            <p className="dsub">Real rooms, ready to visualize. Pick a space, then apply any tile.</p>
          ) : who === "admin" ? (
            <p className="dsub">
              No demo rooms yet. Add them in <a href="#demo-rooms">Demo rooms</a>.
            </p>
          ) : (
            <p className="dsub">Your demo rooms will appear here as soon as they are shared with you.</p>
          )}
          {tabs.length > 2 && (
            <div className="home-chips" role="tablist" aria-label="Room types">
              {tabs.map((c) => (
                <button
                  key={c.name}
                  type="button"
                  role="tab"
                  aria-selected={c === shown}
                  className={"chip" + (c === shown ? " on" : "")}
                  onClick={() => setCategory(c.name)}
                >
                  {c.name}
                  <span className="ct">{c.rooms.length}</span>
                </button>
              ))}
            </div>
          )}
          {demo.error && (
            <p className="home-note" role="alert">
              {demo.error}
            </p>
          )}
          <div className="home-cards">
            {shown.rooms.map((room) => (
              <button
                key={room.id}
                type="button"
                className="rcard"
                disabled={demo.busy}
                onClick={() => {
                  setNoTile(!hasTile);
                  if (hasTile) void demo.open(room);
                }}
              >
                <div className="rimg">
                  <img loading="lazy" src={room.image_url} alt={room.name} />
                </div>
                <div className="rmeta">
                  <b>{room.name}</b>
                  {room.category && <span>{room.category}</span>}
                  <div className="use">Use this room →</div>
                </div>
              </button>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
