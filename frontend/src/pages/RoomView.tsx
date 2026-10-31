import { useEffect, useMemo, useRef, useState } from "react";
import { api, type ComposeLayer, type Marble, type Room, type Scan, type ScanSurface } from "../api";
import { AdjustPanel, type Look } from "../components/AdjustPanel";
import { BeforeAfter } from "../components/BeforeAfter";
import { SurfaceChips } from "../components/SurfaceChips";
import { downscaleImage } from "../image";
import { KINDS, type Kind } from "./Catalogue";

interface Layer {
  product: Marble;
  look: Look;
  /** "all" surfaces of the kind, or one surface id */
  target: "all" | string;
}
type Layers = Partial<Record<Kind, Layer>>;

interface Props {
  products: Marble[];
  initial: { product: Marble; kind: Kind };
  onFix: (room: Room, surface: ScanSurface | undefined, kind: Kind) => void;
  /** A scan changed by the manual editor; applied to the current room. */
  scanPatch?: { roomId: string; scan: Scan; kind: Kind; n: number } | null;
}

const TEXT: Record<Kind, { noun: string; all: string; subject: string; pick: string }> = {
  floor: { noun: "floor", all: "", subject: "floor tiles", pick: "Floor" },
  wall: { noun: "wall", all: "All walls", subject: "wall tiles", pick: "Walls" },
  countertop: { noun: "countertop", all: "All countertops", subject: "countertop", pick: "Countertop" },
};
const ORDER: Kind[] = ["floor", "wall", "countertop"];
const COMPOSE_DELAY_MS = 250;

function defaultLook(kind: Kind): Look {
  return {
    layout: kind === "countertop" ? "continuous" : "straight",
    grout_mm: 2,
    grout_color: "#d8d4cc",
    rotation_deg: 0,
  };
}

function preload(url: string): Promise<void> {
  return new Promise((resolve) => {
    const img = new Image();
    img.onload = img.onerror = () => resolve();
    img.src = url;
  });
}

/** Customer result screen: one room photo, the picked tiles laid automatically. */
export function RoomView({ products, initial, onFix, scanPatch }: Props) {
  const [photo, setPhoto] = useState<string | null>(null); // local preview while scanning
  const [room, setRoom] = useState<Room | null>(null);
  const [scanning, setScanning] = useState(false);
  const [layers, setLayers] = useState<Layers>(() => ({
    [initial.kind]: { product: initial.product, look: defaultLook(initial.kind), target: "all" },
  }));
  const [kind, setKind] = useState<Kind>(initial.kind);
  const [result, setResult] = useState<string | null>(null);
  const [composing, setComposing] = useState(false);
  const [error, setError] = useState<string | null>(null); // photo / scan problems
  const [composeError, setComposeError] = useState<string | null>(null);
  const [choosingFix, setChoosingFix] = useState(false); // "Which wall is wrong?"
  const requestSeq = useRef(0);
  const photoSeq = useRef(0);

  // A different product picked in the catalogue (room kept): add or replace that kind's layer.
  const firstInitial = useRef(true);
  useEffect(() => {
    if (firstInitial.current) {
      firstInitial.current = false;
      return;
    }
    setLayers((ls) => ({
      ...ls,
      [initial.kind]: { product: initial.product, look: ls[initial.kind]?.look ?? defaultLook(initial.kind), target: "all" },
    }));
    setKind(initial.kind);
  }, [initial]);

  // The manual editor saved a surface into the scan.
  useEffect(() => {
    if (!scanPatch) return;
    setRoom((r) => (r && r.id === scanPatch.roomId ? { ...r, scan: scanPatch.scan } : r));
    setKind(scanPatch.kind);
  }, [scanPatch]);

  useEffect(() => () => {
    if (photo) URL.revokeObjectURL(photo);
  }, [photo]);

  const scanOk = room?.scan.status === "ok";
  const surfacesOf = (k: Kind): ScanSurface[] => (room ? room.scan.surfaces.filter((s) => s.kind === k) : []);

  // What to render: one compose layer per kind that has surfaces in this photo.
  const composeLayers = useMemo<ComposeLayer[]>(() => {
    if (!room || room.scan.status !== "ok") return [];
    const out: ComposeLayer[] = [];
    for (const k of ORDER) {
      const layer = layers[k];
      const found = room.scan.surfaces.filter((s) => s.kind === k);
      if (!layer || found.length === 0) continue;
      const one = found.find((s) => s.id === layer.target);
      out.push({ surface_ids: one ? [one.id] : found.map((s) => s.id), marble_id: layer.product.id, ...layer.look });
    }
    return out;
  }, [room, layers]);
  const composeKey = JSON.stringify(composeLayers);

  // Compose shortly after the last change; responses to older requests are dropped.
  useEffect(() => {
    const seq = ++requestSeq.current;
    if (!room || composeLayers.length === 0) {
      setComposing(false);
      setResult(null);
      return;
    }
    setComposing(true);
    const timer = setTimeout(async () => {
      try {
        const { image_url } = await api.compose(room.id, composeLayers);
        await preload(image_url);
        if (seq !== requestSeq.current) return;
        setResult(image_url);
        setComposeError(null);
      } catch (e) {
        if (seq === requestSeq.current) setComposeError((e as Error).message);
      } finally {
        if (seq === requestSeq.current) setComposing(false);
      }
    }, COMPOSE_DELAY_MS);
    return () => clearTimeout(timer);
  }, [room, composeKey]); // composeKey stands for composeLayers

  async function onPhoto(file: File | undefined) {
    if (!file || scanning) return;
    const seq = ++photoSeq.current;
    setError(null);
    setComposeError(null);
    try {
      const blob = await downscaleImage(file);
      if (seq !== photoSeq.current) return;
      setPhoto(URL.createObjectURL(blob));
      setRoom(null);
      setResult(null);
      setScanning(true);
      const created = await api.createRoom(new File([blob], "room.jpg", { type: "image/jpeg" }));
      if (seq === photoSeq.current) setRoom(created);
    } catch (e) {
      if (seq === photoSeq.current) setError(`We couldn't use this photo: ${(e as Error).message}`);
    } finally {
      if (seq === photoSeq.current) setScanning(false);
    }
  }

  function startOver() {
    photoSeq.current++;
    setPhoto(null);
    setRoom(null);
    setResult(null);
    setError(null);
    setComposeError(null);
    setScanning(false);
  }

  function pickProduct(p: Marble) {
    setLayers((ls) => ({ ...ls, [kind]: { product: p, look: ls[kind]?.look ?? defaultLook(kind), target: ls[kind]?.target ?? "all" } }));
  }

  function updateLayer(k: Kind, patch: Partial<Layer>) {
    setLayers((ls) => {
      const layer = ls[k];
      return layer ? { ...ls, [k]: { ...layer, ...patch } } : ls;
    });
  }

  function removeLayer(k: Kind) {
    setLayers((ls) => {
      const next = { ...ls };
      delete next[k];
      return next;
    });
  }

  const active = layers[kind];
  const kindSurfaces = surfacesOf(kind);
  // The tray shows the category's products; the picked one even if the list is stale.
  const tray = products.filter((p) => p.surfaces.includes(kind));
  if (active && !tray.some((p) => p.id === active.product.id)) tray.unshift(active.product);
  // "Fix a surface" replaces the surface being looked at: the only one of its kind, or
  // the one picked in the chips; with several and "All" picked, the customer chooses.
  const pickedSurface = active ? kindSurfaces.find((s) => s.id === active.target) : undefined;
  const fixTarget = kindSurfaces.length === 1 ? kindSurfaces[0] : pickedSurface;
  const mustChooseFix = kindSurfaces.length > 1 && !fixTarget;
  useEffect(() => setChoosingFix(false), [kind, room]);
  const status = scanning ? "Scanning your room…" : composing && !result ? "Laying your tiles…" : null;

  const photoInputs = (
    <div className="photo-buttons">
      <label className="button primary only-touch">
        <input type="file" accept="image/*" capture="environment" disabled={scanning} onChange={(e) => {
          onPhoto(e.target.files?.[0]);
          e.target.value = "";
        }} />
        Take a photo
      </label>
      <label className="button primary-outline">
        <input type="file" accept="image/*" disabled={scanning} onChange={(e) => {
          onPhoto(e.target.files?.[0]);
          e.target.value = "";
        }} />
        Upload a photo
      </label>
    </div>
  );

  if (!photo) {
    return (
      <div className="room-start panel">
        <div className="pick-summary">
          <img src={initial.product.image_url} alt="" />
          <div>
            <span className="eyebrow">Your pick</span>
            <strong>{initial.product.name}</strong>
            <span className="hint">
              {initial.product.width_mm}×{initial.product.height_mm} mm · {initial.product.finish}
            </span>
          </div>
        </div>
        <h1>Now show us your room</h1>
        <p className="lead">
          Take or upload a photo of the room. We find the {TEXT[initial.kind].noun} and lay the tile in its real size
          – furniture stays where it is.
        </p>
        {photoInputs}
        <p className="hint">Tip: stand in a corner and hold the camera level, so more of the room is in view.</p>
        {error && <p className="error">{error}</p>}
      </div>
    );
  }

  return (
    <div className="room-view">
      <section className="room-stage">
        <div className={"stage-frame" + (composeError && result ? " stale" : "")}>
          {room && result ? (
            <BeforeAfter before={room.image_url} after={result} />
          ) : (
            <img className="stage-photo" src={room?.image_url ?? photo} alt="Your room" />
          )}
          {status && (
            <div className="scan-overlay" role="status">
              <div className="scan-line" />
              <span className="scan-label">
                <span className="spinner" />
                {status}
              </span>
            </div>
          )}
          {composeError && result && !composing && <span className="stale-tag">Previous result</span>}
          {!status && composing && (
            <span className="updating" role="status">
              <span className="spinner" />
              Updating…
            </span>
          )}
        </div>
        {room && !scanOk && (
          <div className="notice">
            <span>Automatic placement isn't available right now.</span>
            <button className="small" onClick={() => onFix(room, undefined, kind)}>
              Select it by hand
            </button>
          </div>
        )}
        {room && scanOk && kindSurfaces.length === 0 && (
          <div className="notice">
            <span>We couldn't find a {TEXT[kind].noun} in this photo.</span>
            <button className="small" onClick={() => onFix(room, undefined, kind)}>
              Select it by hand
            </button>
          </div>
        )}
        {error && !scanning && (
          <div className="notice failed" role="alert">
            <span className="error">{error}</span>
            <button className="small" onClick={startOver}>
              Choose another photo
            </button>
          </div>
        )}
        {composeError && (
          <p className="error" role="alert">
            Couldn't apply the latest change{result ? "; showing your previous result" : ""}. {composeError}
          </p>
        )}
      </section>

      <aside className="room-panel panel">
        {ORDER.some((k) => layers[k]) && (
          <ul className="layers" aria-label="In your room">
            {ORDER.map((k) => {
              const l = layers[k];
              if (!l) return null;
              return (
                <li key={k} className={"layer" + (k === kind ? " current" : "")}>
                  <button className="layer-pick" onClick={() => setKind(k)}>
                    <img src={l.product.image_url} alt="" />
                    <span>
                      <small>
                        {TEXT[k].pick}
                        {room && scanOk && surfacesOf(k).length === 0 && " · not found in this photo"}
                      </small>
                      {l.product.name}
                    </span>
                  </button>
                  <button className="layer-remove" aria-label={`Remove ${TEXT[k].subject}`} title="Remove" onClick={() => removeLayer(k)}>
                    ×
                  </button>
                </li>
              );
            })}
          </ul>
        )}

        <nav className="kind-tabs" aria-label="Product type">
          {KINDS.map((k) => (
            <button key={k.kind} className={kind === k.kind ? "active" : ""} onClick={() => setKind(k.kind)}>
              {k.label}
            </button>
          ))}
        </nav>

        {active && kind !== "floor" && kindSurfaces.length > 1 && (
          <SurfaceChips
            allLabel={TEXT[kind].all}
            surfaces={kindSurfaces}
            value={kindSurfaces.some((s) => s.id === active.target) ? active.target : "all"}
            onChange={(target) => updateLayer(kind, { target })}
          />
        )}

        {!active && tray.length > 0 && <p className="hint">Pick one to add it to your room.</p>}
        {tray.length === 0 && <p className="hint">No products in this category yet.</p>}
        <div className="tray">
          {tray.map((p) => (
            <button
              key={p.id}
              className={"tray-item" + (active?.product.id === p.id ? " active" : "")}
              aria-pressed={active?.product.id === p.id}
              onClick={() => pickProduct(p)}
              title={`${p.name} · ${p.width_mm}×${p.height_mm} mm`}
            >
              <img src={p.image_url} alt="" />
              <span className="tray-name">{p.name}</span>
              <span className="tray-size">
                {p.width_mm}×{p.height_mm}
              </span>
            </button>
          ))}
        </div>

        {active && (
          <AdjustPanel
            key={kind}
            subject={TEXT[kind].subject}
            look={active.look}
            onChange={(look) => updateLayer(kind, { look })}
          />
        )}

        <div className="room-actions">
          {result && !composing ? (
            <a className="button primary" href={result} download="my-room.jpg">
              Download
            </a>
          ) : (
            <span className="button primary disabled" aria-disabled="true">
              Download
            </span>
          )}
          {choosingFix && room && (
            <div className="fix-chooser" role="group" aria-label={`Which ${TEXT[kind].noun} is wrong?`}>
              <span className="hint">Which {TEXT[kind].noun} is wrong?</span>
              <div className="chips">
                {kindSurfaces.map((s) => (
                  <button key={s.id} className="chip" onClick={() => onFix(room, s, kind)}>
                    {s.label}
                  </button>
                ))}
                <button className="chip" onClick={() => onFix(room, undefined, kind)}>
                  Add a missing {TEXT[kind].noun}
                </button>
                <button className="chip ghost" onClick={() => setChoosingFix(false)}>
                  Cancel
                </button>
              </div>
            </div>
          )}
          <div className="row">
            <button
              className="ghost small"
              disabled={!room}
              aria-expanded={mustChooseFix ? choosingFix : undefined}
              onClick={() => {
                if (!room) return;
                if (mustChooseFix) setChoosingFix((c) => !c);
                else onFix(room, fixTarget, kind);
              }}
            >
              Fix a surface
            </button>
            <label className="button ghost small">
              <input type="file" accept="image/*" disabled={scanning} onChange={(e) => {
                onPhoto(e.target.files?.[0]);
                e.target.value = "";
              }} />
              New photo
            </label>
          </div>
        </div>
      </aside>
    </div>
  );
}
