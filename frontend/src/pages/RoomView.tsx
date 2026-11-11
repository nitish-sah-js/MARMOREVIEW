import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type ComposeLayer, type Marble, type Room, type Scan, type ScanSurface } from "../api";
import { AdjustPanel, type Look } from "../components/AdjustPanel";
import { BeforeAfter } from "../components/BeforeAfter";
import { SplitEditor, type SplitTool } from "../components/SplitEditor";
import { SurfaceChips } from "../components/SurfaceChips";
import { MAX_LINES, partsAfterAdd, partsAfterRemove, snapLine, type PartInfo, type SplitLine } from "../partition";
import { downscaleImage } from "../image";
import { KINDS, type Kind } from "./Catalogue";

interface Layer {
  product: Marble;
  look: Look;
  /** "all" surfaces of the kind, or one surface id */
  target: "all" | string;
}
type Layers = Partial<Record<Kind, Layer>>;

/** A surface's split as saved: its lines and part tiles. */
interface SplitState {
  lines: SplitLine[];
  parts: Record<string, string | null>;
}
const SPLIT_HISTORY = 50; // undo steps kept

/** A layer as kept in the room's link (#room=…&layers=…). */
export interface StoredLayer {
  k: Kind;
  p: string; // product id
  t: "all" | string;
  l: Look;
}

/** The room's link: the room and its layers, so a reload (or the link) reopens it. */
export function roomLink(roomId: string, kind: Kind, layers: StoredLayer[]): string {
  return `#room=${roomId}&kind=${kind}&layers=${encodeURIComponent(JSON.stringify(layers))}`;
}

export function parseRoomLink(hash: string): { id: string; kind: Kind | null; layers: StoredLayer[] } | null {
  const m = hash.match(/^#room=([0-9a-f]{16})(?:&kind=(floor|wall|countertop))?(?:&layers=(.*))?$/);
  if (!m) return null;
  const kind = (m[2] as Kind | undefined) ?? null;
  try {
    const layers = m[3] ? (JSON.parse(decodeURIComponent(m[3])) as StoredLayer[]) : [];
    return { id: m[1], kind, layers: Array.isArray(layers) ? layers : [] };
  } catch {
    return { id: m[1], kind, layers: [] };
  }
}

interface Props {
  products: Marble[];
  initial: { product: Marble; kind: Kind };
  /** Reopen this room (from its link) instead of asking for a photo. */
  restore?: { room: Room; layers: StoredLayer[] } | null;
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
export function RoomView({ products, initial, onFix, scanPatch, restore }: Props) {
  const [photo, setPhoto] = useState<string | null>(restore?.room.image_url ?? null); // local preview while scanning
  const [room, setRoom] = useState<Room | null>(restore?.room ?? null);
  const [scanning, setScanning] = useState(false);
  const [layers, setLayers] = useState<Layers>(() => {
    if (restore) {
      const out: Layers = {};
      for (const s of restore.layers) {
        const product = products.find((p) => p.id === s.p);
        if (product && ORDER.includes(s.k)) out[s.k] = { product, look: s.l ?? defaultLook(s.k), target: s.t ?? "all" };
      }
      if (Object.keys(out).length) return out;
    }
    return { [initial.kind]: { product: initial.product, look: defaultLook(initial.kind), target: "all" } };
  });
  const [kind, setKind] = useState<Kind>(initial.kind);
  const [result, setResult] = useState<string | null>(null);
  const [composing, setComposing] = useState(false);
  const [error, setError] = useState<string | null>(null); // photo / scan problems
  const [composeError, setComposeError] = useState<string | null>(null);
  const [choosingFix, setChoosingFix] = useState(false); // "Which wall is wrong?"
  // Split mode: one surface cut by straight lines into parts, each with its own tile.
  const [splitting, setSplitting] = useState(false);
  const [splitTool, setSplitTool] = useState<SplitTool>("draw");
  const [selectedPart, setSelectedPart] = useState<string | null>(null);
  const [partInfo, setPartInfo] = useState<PartInfo[]>([]);
  const [savingSplit, setSavingSplit] = useState(false);
  const [splitError, setSplitError] = useState<string | null>(null);
  const [splitHistory, setSplitHistory] = useState<{ undo: SplitState[]; redo: SplitState[] }>({ undo: [], redo: [] });
  const splitBusy = useRef(false); // a split save is on its way
  const onParts = useCallback((p: PartInfo[]) => setPartInfo(p), []);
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

  // The room's link in the address bar: a reload (or sending the link) reopens the room.
  useEffect(() => {
    const here = window.location.hash;
    if (room) {
      const stored: StoredLayer[] = ORDER.flatMap((k) => {
        const l = layers[k];
        return l ? [{ k, p: l.product.id, t: l.target, l: l.look }] : [];
      });
      const link = roomLink(room.id, kind, stored);
      if (here !== link && !here.startsWith("#shop")) window.history.replaceState(null, "", link);
    } else if (here.startsWith("#room=")) {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    }
  }, [room, layers, kind]);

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
  const splitTarget = fixTarget; // the surface being split: the only one of its kind, or the picked one
  useEffect(() => {
    if (splitting && !splitTarget) setSplitting(false);
  }, [splitting, splitTarget]);
  useEffect(() => setSelectedPart(null), [kind, splitTarget?.id]);
  // The surface's alpha as stored; a new version whenever the scan changes (a fix).
  const maskVersion = useMemo(() => Date.now(), [room?.scan]); // eslint-disable-line react-hooks/exhaustive-deps
  const productById = useMemo(() => new Map(products.map((p) => [p.id, p])), [products]);

  // Lines snap to the surface's own directions (its vertical / horizontal) when close.
  const snapSplit = useCallback(
    (line: SplitLine) =>
      splitTarget ? snapLine(line, splitTarget.quad, splitTarget.width_mm, splitTarget.height_mm) : line,
    [splitTarget],
  );

  // Every saved split change (lines added / moved / removed, part tiles) can be undone and
  // redone; the history belongs to one surface of one room.
  useEffect(() => setSplitHistory({ undo: [], redo: [] }), [room?.id, splitTarget?.id]);

  /** Saves the surface's lines and part tiles; `how` says what it does to the history
   * (only a save the server took changes it). One save at a time: others are dropped. */
  async function saveSplit(lines: SplitLine[], parts: Record<string, string | null>, how: "do" | "undo" | "redo" = "do") {
    if (!room || !splitTarget || splitBusy.current) return;
    splitBusy.current = true;
    const before: SplitState = { lines: splitTarget.splits, parts: splitTarget.parts };
    const surfaceId = splitTarget.id;
    setSavingSplit(true);
    setSplitError(null);
    try {
      const scan = await api.saveSplits(room.id, surfaceId, lines, parts);
      setRoom((r) => (r && r.id === room.id ? { ...r, scan } : r));
      setSplitHistory((h) => {
        if (how === "undo") return { undo: h.undo.slice(0, -1), redo: [...h.redo, before] };
        if (how === "redo") return { undo: [...h.undo, before].slice(-SPLIT_HISTORY), redo: h.redo.slice(0, -1) };
        return { undo: [...h.undo, before].slice(-SPLIT_HISTORY), redo: [] };
      });
    } catch (e) {
      setSplitError((e as Error).message);
    } finally {
      splitBusy.current = false;
      setSavingSplit(false);
    }
  }

  function undoSplit() {
    const prev = splitHistory.undo[splitHistory.undo.length - 1];
    if (!prev) return;
    setSelectedPart(null);
    saveSplit(prev.lines, prev.parts, "undo");
  }

  function redoSplit() {
    const next = splitHistory.redo[splitHistory.redo.length - 1];
    if (!next) return;
    setSelectedPart(null);
    saveSplit(next.lines, next.parts, "redo");
  }

  // Ctrl+Z / Ctrl+Y (Ctrl+Shift+Z, Cmd on a Mac) while splitting.
  const splitKeys = useRef({ undoSplit, redoSplit });
  splitKeys.current = { undoSplit, redoSplit };
  useEffect(() => {
    if (!splitting) return;
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable)) return;
      if (!(e.ctrlKey || e.metaKey) || e.altKey) return;
      const key = e.key.toLowerCase();
      if (key === "z" && !e.shiftKey) splitKeys.current.undoSplit();
      else if (key === "y" || (key === "z" && e.shiftKey)) splitKeys.current.redoSplit();
      else return;
      e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [splitting]);

  function setPartTile(key: string, tile: string | null | undefined) {
    if (!splitTarget) return;
    const parts = { ...splitTarget.parts };
    if (tile === undefined) delete parts[key];
    else parts[key] = tile;
    saveSplit(splitTarget.splits, parts);
  }

  function partTileName(key: string): string {
    const parts = splitTarget?.parts ?? {};
    if (!(key in parts)) return active ? `${active.product.name} (main)` : "Main tile";
    const id = parts[key];
    return id === null ? "No tile" : productById.get(id)?.name ?? "Tile";
  }
  const status = scanning ? "Scanning your room…" : composing && !result ? "Laying your tiles…" : null;
  // In split mode with a part picked, the tray shows (and sets) that part's tile.
  function trayActive(id: string): boolean {
    if (splitting && selectedPart && splitTarget) {
      const parts = splitTarget.parts;
      return selectedPart in parts ? parts[selectedPart] === id : active?.product.id === id;
    }
    return active?.product.id === id;
  }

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
          {room && splitting && splitTarget ? (
            <SplitEditor
              imageUrl={result ?? room.image_url}
              maskUrl={`/files/scans/${room.id}/${splitTarget.id}.png?v=${maskVersion}`}
              width={room.width}
              height={room.height}
              lines={splitTarget.splits}
              selected={selectedPart}
              tool={splitTool}
              snap={snapSplit}
              onAddLine={(line) => {
                setSelectedPart(null);
                saveSplit([...splitTarget.splits, line], partsAfterAdd(splitTarget.parts));
              }}
              onMoveLine={(index, line) =>
                // same line, same sides (SplitEditor keeps its direction): the part tiles stay
                saveSplit(splitTarget.splits.map((l, i) => (i === index ? line : l)), splitTarget.parts)
              }
              busy={savingSplit}
              onPick={(key) => setSelectedPart(key)}
              onParts={onParts}
            />
          ) : room && result ? (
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

        {active && room && scanOk && !splitting && (
          <button
            className="ghost small"
            disabled={!splitTarget}
            title={splitTarget ? "" : `Pick one ${TEXT[kind].noun} above first`}
            onClick={() => {
              setSplitting(true);
              setSplitTool(splitTarget && splitTarget.splits.length ? "pick" : "draw");
            }}
          >
            {splitTarget && splitTarget.splits.length
              ? `Edit parts of ${splitTarget.label.toLowerCase()}`
              : `Split ${splitTarget ? splitTarget.label.toLowerCase() : "a " + TEXT[kind].noun} into parts`}
          </button>
        )}
        {active && !splitTarget && kindSurfaces.length > 1 && !splitting && (
          <p className="hint">To split a {TEXT[kind].noun} into parts, pick it above.</p>
        )}
        {splitting && splitTarget && (
          <div className="split-panel">
            <div className="row">
              <button className={"small" + (splitTool === "draw" ? " active" : "")} aria-pressed={splitTool === "draw"}
                onClick={() => setSplitTool("draw")}>
                Draw line
              </button>
              <button className={"small" + (splitTool === "pick" ? " active" : "")} aria-pressed={splitTool === "pick"}
                disabled={!splitTarget.splits.length} onClick={() => setSplitTool("pick")}>
                Pick part
              </button>
            </div>
            <div className="row split-history">
              <button className="small ghost" disabled={savingSplit || !splitHistory.undo.length}
                title="Undo (Ctrl+Z)" onClick={undoSplit}>
                ↶ Undo
              </button>
              <button className="small ghost" disabled={savingSplit || !splitHistory.redo.length}
                title="Redo (Ctrl+Y)" onClick={redoSplit}>
                Redo ↷
              </button>
            </div>
            <p className="hint">
              {splitTool === "draw"
                ? splitTarget.splits.length >= MAX_LINES
                  ? `That's the most lines a ${TEXT[kind].noun} can have (${MAX_LINES}); remove one to draw another.`
                  : `Tap two points on the photo: the line through them splits the whole ${TEXT[kind].noun}.`
                : "Tap a part on the photo (or below), then pick its tile from the tray."}
              {splitTarget.splits.length > 0 && " Drag a line's dot to turn it, or the line to move it."}
            </p>
            {splitTarget.splits.length > 0 && (
              <div className="split-lines">
                {splitTarget.splits.map((_, i) => (
                  <button key={i} className="chip" disabled={savingSplit} title="Remove this line"
                    onClick={() => {
                      setSelectedPart(null);
                      saveSplit(splitTarget.splits.filter((__, j) => j !== i), partsAfterRemove(splitTarget.parts, i));
                    }}>
                    Line {i + 1} ×
                  </button>
                ))}
                <button className="chip ghost" disabled={savingSplit}
                  onClick={() => {
                    setSelectedPart(null);
                    saveSplit([], {});
                  }}>
                  Remove all
                </button>
              </div>
            )}
            {splitTarget.splits.length > 0 && partInfo.length > 0 && (
              <ul className="parts" aria-label="Parts">
                {partInfo.map((p) => (
                  <li key={p.key}>
                    <button className={"part" + (p.key === selectedPart ? " active" : "")}
                      onClick={() => {
                        setSelectedPart(p.key);
                        setSplitTool("pick");
                      }}>
                      <span className="part-no">{p.number}</span>
                      {partTileName(p.key)}
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {selectedPart && (
              <div className="row">
                <button className="small" disabled={savingSplit} onClick={() => setPartTile(selectedPart, null)}>
                  No tile here
                </button>
                <button className="small ghost" disabled={savingSplit} onClick={() => setPartTile(selectedPart, undefined)}>
                  Main tile
                </button>
              </div>
            )}
            {splitError && <p className="error">{splitError}</p>}
            <button className="primary small" onClick={() => {
              setSplitting(false);
              setSelectedPart(null);
            }}>
              Done
            </button>
          </div>
        )}
        {!active && tray.length > 0 && <p className="hint">Pick one to add it to your room.</p>}
        {tray.length === 0 && <p className="hint">No products in this category yet.</p>}
        <div className="tray">
          {tray.map((p) => (
            <button
              key={p.id}
              className={"tray-item" + (trayActive(p.id) ? " active" : "")}
              aria-pressed={trayActive(p.id)}
              onClick={() => (splitting && selectedPart ? setPartTile(selectedPart, p.id) : pickProduct(p))}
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
