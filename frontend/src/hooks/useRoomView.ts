/**
 * The logic of the RoomView page: its requests, the state they feed, and what a click does.
 * The page itself (`pages/RoomView.tsx`) only renders what this hands it.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  api, type ComposeLayer, type EdgeSettings, type Kind, type Look, type Marble, type Room, type ScanSurface, type SkirtingState,
} from "../api";
import { useAuth } from "../auth";
import { type SplitTool } from "../components/SplitEditor";
import { undoRedoKey } from "../lib/keys";
import { isGroupTarget, surfaceTargets, targetIds, type SurfaceTarget } from "../lib/surfaceGroups";
import { snapLine, type PartInfo, type SplitLine } from "../lib/partition";
import { preloadImage } from "../lib/image";
import { restoreLayers, roomLink, type StoredLayer } from "../lib/restore";
import type { ScanPatch } from "../lib/shell";
import { aheadWords, prepareRoomUpload } from "../lib/roomUpload";
import { useQueuePlace } from "./useQueuePlace";

interface Layer {
  product: Marble;
  look: Look;
  /** "all" surfaces of the kind, or one surface id */
  target: "all" | string;
  /** Countertop-only room preview override; the product keeps its own defaults. */
  edge?: EdgeSettings;
}
type Layers = Partial<Record<Kind, Layer>>;

/** A surface's split as saved: its lines and part tiles. */
interface SplitState {
  lines: SplitLine[];
  parts: Record<string, string | null>;
}
const SPLIT_HISTORY = 50; // undo steps kept

export interface Props {
  products: Marble[];
  initial: { product: Marble; kind: Kind };
  /** Reopen this room (from its link) instead of asking for a photo. */
  restore?: { room: Room; layers: StoredLayer[]; skirting?: boolean } | null;
  onFix: (room: Room, surface: ScanSurface | undefined, kind: Kind) => void;
  /** A scan changed by the manual editor; applied to the current room. */
  scanPatch?: ScanPatch | null;
  /** A photo to start with (chosen on the home page): uploaded as if it had been picked here. */
  start?: { file: File; n: number } | null;
}

export const TEXT: Record<Kind, { noun: string; all: string; subject: string; pick: string }> = {
  floor: { noun: "floor", all: "", subject: "floor tiles", pick: "Floor" },
  wall: { noun: "wall", all: "All walls", subject: "wall tiles", pick: "Walls" },
  countertop: { noun: "countertop", all: "All countertops", subject: "countertop", pick: "Countertop" },
};
export const ORDER: Kind[] = ["floor", "wall", "countertop"];
const COMPOSE_DELAY_MS = 250;

function defaultLook(kind: Kind): Look {
  return {
    layout: kind === "countertop" ? "continuous" : "straight",
    grout_mm: 2,
    grout_color: "#d8d4cc",
    rotation_deg: 0,
  };
}

/** A countertop layer starts with the product's physical edge values. */
export function productEdge(product: Marble): EdgeSettings {
  return {
    thickness_mm: product.thickness_mm,
    overhang_mm: product.overhang_mm,
    edge_profile: product.edge_profile,
  };
}

export function useRoomView(props: Props) {
  const { products, initial, scanPatch, restore, start } = props;
  const { user } = useAuth();
  const [photo, setPhoto] = useState<string | null>(restore?.room.image_url ?? null); // local preview while scanning
  const [room, setRoom] = useState<Room | null>(restore?.room ?? null);
  const [scanning, setScanning] = useState(false);
  // The upload's ticket while it is in flight: the server scans one room at a time, and
  // says how many are ahead of this one.
  const [ticket, setTicket] = useState<string | null>(null);
  const ahead = useQueuePlace(ticket);
  // The photo is being decoded and shrunk in the browser (a 12-50 MP photo takes a moment
  // on a phone): said at once, so the tap is seen to have done something.
  const [preparing, setPreparing] = useState(false);
  // The server's copy of the photo, once it has loaded: until then the stage keeps the local
  // preview (swapped at once, a slow network showed a black frame where the photo was).
  const [serverPhotoLoaded, setServerPhotoLoaded] = useState<string | null>(null);
  // The photo on screen; brought back into view when the editor hands a fixed surface back.
  const stageRef = useRef<HTMLDivElement>(null);
  const [layers, setLayers] = useState<Layers>(() => {
    if (restore) {
      // A layer whose tile is not offered for its kind (or not in this browser)
      // is left out: the server refuses it, so the room would show an error.
      const out: Layers = {};
      for (const [k, l] of Object.entries(restoreLayers(products, restore.layers))) {
        const kind = k as Kind;
        out[kind] = {
          product: l.product,
          look: l.look ?? defaultLook(kind),
          target: l.target,
          edge: l.edge ?? (kind === "countertop" ? productEdge(l.product) : undefined),
        };
      }
      if (Object.keys(out).length) return out;
    }
    return {
      [initial.kind]: {
        product: initial.product,
        look: defaultLook(initial.kind),
        target: "all",
        edge: initial.kind === "countertop" ? productEdge(initial.product) : undefined,
      },
    };
  });
  const [kind, setKind] = useState<Kind>(initial.kind);
  const [result, setResult] = useState<string | null>(null);
  // The skirting: on for every new room, sent with every compose, kept in the room's link. What the
  // compose last said of it ("on" / "off" as drawn, "none" where the switch can do nothing, also
  // when the server sends no such key) decides whether the checkbox is shown at all.
  const [skirting, setSkirting] = useState(restore?.skirting ?? true);
  const [skirtingAnswer, setSkirtingAnswer] = useState<SkirtingState>("none");
  const [composing, setComposing] = useState(false);
  const [error, setError] = useState<string | null>(null); // photo / scan problems
  const [composeError, setComposeError] = useState<string | null>(null);
  const [choosingFix, setChoosingFix] = useState(false); // "Which wall is wrong?"
  const [removing, setRemoving] = useState(false); // a surface is being taken out of the scan
  const [removeError, setRemoveError] = useState<string | null>(null);
  const [cladNote, setCladNote] = useState<string | null>(null); // why a box was saved as one surface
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
      [initial.kind]: {
        product: initial.product,
        look: ls[initial.kind]?.look ?? defaultLook(initial.kind),
        target: "all",
        edge: initial.kind === "countertop" ? productEdge(initial.product) : undefined,
      },
    }));
    setKind(initial.kind);
  }, [initial]);

  // The catalogue was read again (a product edited on the seller's page, somebody
  // signed in): the layers keep a copy of their product, so give them the fresh one.
  useEffect(() => {
    setLayers((ls) => {
      let changed = false;
      const out: Layers = {};
      for (const k of Object.keys(ls) as Kind[]) {
        const l = ls[k]!;
        const fresh = products.find((p) => p.id === l.product.id);
        out[k] = fresh && fresh !== l.product ? { ...l, product: fresh } : l;
        changed = changed || out[k] !== l;
      }
      return changed ? out : ls;
    });
  }, [products]);

  // The manual editor saved a surface into the scan.
  useEffect(() => {
    if (!scanPatch) return;
    // Back from the editor: the page kept the editor's scroll, which on a phone left the
    // photo mostly above the screen. Show the photo (only if it is not already in view).
    const raf = typeof window.requestAnimationFrame === "function" ? window.requestAnimationFrame : (f: () => void) => setTimeout(f, 0);
    raf(() => {
      const stage = stageRef.current;
      if (!stage) return;
      const top = stage.getBoundingClientRect().top;
      if (top < 0 || top > window.innerHeight / 2) stage.scrollIntoView?.({ block: "start" });
    });
    setRoom((r) => (r && r.id === scanPatch.roomId ? { ...r, scan: scanPatch.scan } : r));
    setKind(scanPatch.kind);
    // Asked to tile every side of an object, but it was saved as one surface: say why.
    const reason = scanPatch.scan.clad?.reason;
    setCladNote(reason === "one_plane" ? "No separate sides were found here, so it was saved as one surface."
      : reason === "no_depth" ? "This photo has no depth to find the sides, so it was saved as one surface."
      : null);
  }, [scanPatch]);

  useEffect(() => () => {
    if (photo?.startsWith("blob:")) URL.revokeObjectURL(photo); // a reopened room's photo is the server's
  }, [photo]);

  // The server's photo is shown once it has loaded (a reopened room's is the server's already).
  const roomImage = room?.image_url ?? null;
  useEffect(() => {
    if (!roomImage) return;
    let live = true;
    preloadImage(roomImage).then(() => {
      // a photo that fails to load is shown anyway: the browser says what is wrong with it
      if (live) setServerPhotoLoaded(roomImage);
    });
    return () => {
      live = false;
    };
  }, [roomImage]);
  const stagePhoto = roomImage && (serverPhotoLoaded === roomImage || !photo) ? roomImage : photo;

  // The room's link in the address bar: a reload (or sending the link) reopens the room.
  useEffect(() => {
    const here = window.location.hash;
    if (room) {
      const stored: StoredLayer[] = ORDER.flatMap((k) => {
        const l = layers[k];
        return l ? [{ k, p: l.product.id, t: l.target, l: l.look, e: l.edge }] : [];
      });
      const link = roomLink(room.id, kind, stored, skirting);
      // The seller's own page and the admin's are separate: do not steal their hash.
      if (here !== link && !here.startsWith("#seller") && !here.startsWith("#admin")) {
        window.history.replaceState(null, "", link);
      }
    } else if (here.startsWith("#room=")) {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    }
  }, [room, layers, kind, skirting]);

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
      // A layer that named one surface (or one clad object) must not quietly become all
      // of them: what it named is gone, so the layer is left out.
      const ids = targetIds(found, layer.target);
      if (ids.length === 0) continue;
      out.push({
        surface_ids: ids,
        marble_id: layer.product.id,
        ...layer.look,
        ...(k === "countertop" && layer.edge ? layer.edge : {}),
      });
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
      setSkirtingAnswer("none");
      return;
    }
    setComposing(true);
    const timer = setTimeout(async () => {
      try {
        const { image_url, skirting: said } = await api.compose(room.id, composeLayers, skirting);
        if (!(await preloadImage(image_url))) throw new Error("The result image could not be loaded");
        if (seq !== requestSeq.current) return;
        setResult(image_url);
        setSkirtingAnswer(said === "on" || said === "off" ? said : "none");
        setComposeError(null);
      } catch (e) {
        if (seq === requestSeq.current) {
          setComposeError((e as Error).message);
          setSkirtingAnswer("none");
        }
      } finally {
        if (seq === requestSeq.current) setComposing(false);
      }
    }, COMPOSE_DELAY_MS);
    return () => clearTimeout(timer);
  }, [room, composeKey, skirting]); // composeKey stands for composeLayers

  async function onPhoto(file: File | undefined) {
    if (!file || scanning || preparing) return;
    const seq = ++photoSeq.current;
    setError(null);
    setComposeError(null);
    setPreparing(true);
    try {
      let prepared: Awaited<ReturnType<typeof prepareRoomUpload>>;
      try {
        prepared = await prepareRoomUpload(file);
      } finally {
        if (seq === photoSeq.current) setPreparing(false);
      }
      const { blob, form } = prepared;
      if (seq !== photoSeq.current) return;
      setPhoto(URL.createObjectURL(blob));
      setRoom(null);
      setResult(null);
      setSkirting(true); // a new room starts with the skirting on
      setScanning(true);
      setTicket(prepared.ticket);
      const created = await api.createRoom(form);
      if (seq === photoSeq.current) setRoom(created);
    } catch (e) {
      if (seq === photoSeq.current) setError(`We couldn't use this photo: ${(e as Error).message}`);
    } finally {
      if (seq === photoSeq.current) {
        setScanning(false);
        setTicket(null);
      }
    }
  }

  // A photo chosen on the home page: each start is uploaded once.
  const startedN = useRef(0);
  useEffect(() => {
    if (!start || start.n === startedN.current) return;
    startedN.current = start.n;
    void onPhoto(start.file);
  }, [start]); // eslint-disable-line react-hooks/exhaustive-deps

  /** A room that is there already (a preset's copy): shown as a fresh upload would be. */
  const openRoom = useCallback((opened: Room) => {
    photoSeq.current++;
    setError(null);
    setComposeError(null);
    setPhoto(opened.image_url);
    setRoom(opened);
    setResult(null);
    setSkirting(true);
    setScanning(false);
    setPreparing(false);
    setTicket(null);
  }, []);

  /** The open room was saved as a preset, renamed, or taken off the presets. */
  const setRoomPreset = useCallback((preset: Room["preset"]) => setRoom((r) => (r ? { ...r, preset } : r)), []);

  function startOver() {
    photoSeq.current++;
    setPhoto(null);
    setRoom(null);
    setResult(null);
    setSkirting(true);
    setError(null);
    setComposeError(null);
    setScanning(false);
    setPreparing(false);
    setTicket(null);
  }

  function pickProduct(p: Marble) {
    setLayers((ls) => ({
      ...ls,
      [kind]: {
        product: p,
        look: ls[kind]?.look ?? defaultLook(kind),
        target: ls[kind]?.target ?? "all",
        edge: kind === "countertop" ? productEdge(p) : undefined,
      },
    }));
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

  /** Back to the room as it was photographed: every tile taken off (the splits and the fixes stay). */
  function resetRoom() {
    setLayers({});
    setSkirting(true);
  }

  const active = layers[kind];
  const kindSurfaces = surfacesOf(kind);
  // The tray shows the category's products; the picked one even if the list is stale.
  const tray = products.filter((p) => p.surfaces.includes(kind));
  if (active && !tray.some((p) => p.id === active.product.id)) tray.unshift(active.product);
  // The surface being looked at: the only one of its kind, or the one picked in the chips.
  // A clad object's faces are one chip (`surfaceGroups.ts`); fixing it fixes the whole object.
  // "Fix a surface" goes straight to the floor (there is only ever one). For walls and
  // countertops it always asks: fix one, add a missing one, or remove one. With a single
  // wall it used to replace that wall without asking, so a second wall could never be
  // added, and a wall found wrongly (two walls as one) could not be taken out.
  const targets = surfaceTargets(kindSurfaces);
  const firstOf = (ids: string[] | undefined) => kindSurfaces.find((s) => s.id === ids?.[0]);
  const pickedTarget = active ? targets.find((t) => t.id === active.target) : undefined;
  const fixTarget = targets.length === 1 ? firstOf(targets[0].surfaceIds) : firstOf(pickedTarget?.surfaceIds);
  const mustChooseFix = kind !== "floor" && targets.length > 0;
  useEffect(() => {
    setChoosingFix(false);
    setRemoveError(null);
  }, [kind, room]);
  // The surface being split: the only one of its kind, or the picked one; never a clad
  // object (one chip, several surfaces).
  const splitTarget = fixTarget && !fixTarget.group ? fixTarget : undefined;
  const pickedBox = !!fixTarget?.group || (!!active && isGroupTarget(active.target));
  useEffect(() => {
    if (splitting && !splitTarget) setSplitting(false);
  }, [splitting, splitTarget]);
  useEffect(() => setSelectedPart(null), [kind, splitTarget?.id]);
  // The surface's alpha as stored; a new version whenever the scan changes (a fix).
  const [maskVersion, setMaskVersion] = useState(0);
  useEffect(() => setMaskVersion((v) => v + 1), [room?.scan]);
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
    if (!room || !splitTarget) return;
    if (splitBusy.current) {
      // A save is on its way: say so instead of dropping the edit silently.
      setSplitError("Still saving the last change — try again in a moment.");
      return;
    }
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

  /** Takes a surface (or a clad object, all its faces) out of the scan, after asking:
   * it cannot be undone, only drawn again. */
  async function removeTarget(target: SurfaceTarget) {
    if (!room || removing) return;
    const noun = TEXT[kind].noun;
    if (!window.confirm(`Remove ${target.label}? You can draw it again with "Add a missing ${noun}".`)) return;
    setRemoving(true);
    setRemoveError(null);
    try {
      const scan = await api.removeSurface(room.id, target.surfaceIds[0]);
      setRoom((r) => (r && r.id === room.id ? { ...r, scan } : r));
      // A tile placed on just that surface goes to the ones that are left.
      setLayers((ls) => {
        const layer = ls[kind];
        return layer && layer.target === target.id ? { ...ls, [kind]: { ...layer, target: "all" } } : ls;
      });
    } catch (e) {
      setRemoveError((e as Error).message);
    } finally {
      setRemoving(false);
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
      const what = undoRedoKey(e);
      if (!what) return;
      if (what === "undo") splitKeys.current.undoSplit();
      else splitKeys.current.redoSplit();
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
  const status = preparing
    ? "Preparing your photo…"
    : scanning
      ? aheadWords(ahead)
        ? `Waiting for the scanner… ${aheadWords(ahead)}`
        : "Scanning your room… about 15 seconds"
      : composing && !result
        ? "Laying your tiles…"
        : null;
  // A new photo cannot be chosen while one is being prepared or scanned.
  const photoBusy = scanning || preparing;
  // In split mode with a part picked, the tray shows (and sets) that part's tile.
  function trayActive(id: string): boolean {
    if (splitting && selectedPart && splitTarget) {
      const parts = splitTarget.parts;
      return selectedPart in parts ? parts[selectedPart] === id : active?.product.id === id;
    }
    return active?.product.id === id;
  }

  return {
    active,
    choosingFix,
    cladNote,
    composeError,
    composing,
    error,
    firstOf,
    fixTarget,
    kind,
    kindSurfaces,
    layers,
    maskVersion,
    mustChooseFix,
    onParts,
    onPhoto,
    openRoom,
    partInfo,
    partTileName,
    photo,
    pickedBox,
    photoBusy,
    pickProduct,
    preparing,
    redoSplit,
    removeError,
    removeLayer,
    removeTarget,
    removing,
    resetRoom,
    result,
    room,
    saveSplit,
    savingSplit,
    scanning,
    scanOk,
    selectedPart,
    skirting,
    skirtingAnswer,
    setChoosingFix,
    setKind,
    setPartTile,
    setRoomPreset,
    setSelectedPart,
    setSkirting,
    setSplitting,
    setSplitTool,
    snapSplit,
    splitError,
    splitHistory,
    splitTarget,
    splitting,
    splitTool,
    stagePhoto,
    stageRef,
    startOver,
    status,
    surfacesOf,
    targets,
    tray,
    trayActive,
    undoSplit,
    updateLayer,
    user,
  };
}
