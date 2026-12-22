/**
 * The logic of the RoomView page: its requests, the state they feed, and what a click does.
 * The page itself (`pages/RoomView.tsx`) only renders what this hands it.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  api, type EdgeSettings, type Kind, type Look, type Marble, type Room, type ScanSurface, type SkirtingState,
} from "../api";
import { useAuth } from "../auth";
import { type SplitTool } from "../components/SplitEditor";
import { undoRedoKey } from "../lib/keys";
import { isGroupTarget, surfaceTargets, type SurfaceTarget } from "../lib/surfaceGroups";
import { snapLine, type PartInfo, type SplitLine } from "../lib/partition";
import { preloadImage } from "../lib/image";
import { restoreTiles, roomLink, storeTiles, type StoredLayer } from "../lib/restore";
import type { ScanPatch } from "../lib/shell";
import {
  carryTile, changeTile, composeLayersOf, defaultLook, differing, forNewRoom, forScan, freshProducts, layTile, ORDER, overview,
  productEdge, takeOff, targetsOf, tileOn, type Laid, type RoomTiles,
} from "../lib/surfaceTiles";
import { aheadWords, prepareRoomUpload } from "../lib/roomUpload";
import { useQueuePlace } from "./useQueuePlace";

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
  start?: { file: File; n: number; visit?: string } | null;
  /** Which room is open here now (null: none yet). */
  onRoom?: (id: string | null) => void;
}

export const TEXT: Record<Kind, { noun: string; all: string; subject: string; pick: string }> = {
  floor: { noun: "floor", all: "", subject: "floor tiles", pick: "Floor" },
  wall: { noun: "wall", all: "All walls", subject: "wall tiles", pick: "Walls" },
  countertop: { noun: "countertop", all: "All countertops", subject: "countertop", pick: "Countertop" },
};
const COMPOSE_DELAY_MS = 250;

/** A product as it is laid when it is picked: with the look that is there already, if any. */
function laidAs(product: Marble, kind: Kind, look: Look | undefined): Laid {
  return { product, look: look ?? defaultLook(kind), ...(kind === "countertop" ? { edge: productEdge(product) } : {}) };
}

/** The surface each kind starts with selected: the one a link laid its only tile on, else all. */
function startAt(tiles: RoomTiles): Partial<Record<Kind, string>> {
  const out: Partial<Record<Kind, string>> = {};
  for (const k of ORDER) {
    const own = Object.keys(tiles[k]?.own ?? {});
    if (!tiles[k]?.all && own.length === 1) out[k] = own[0];
  }
  return out;
}

/** Where the buttons say the next tile goes: one surface, or all (also when the picked one is gone,
 *  and when there is only one: no buttons are shown, and a wall added later takes its tile). */
function pickedOf(targets: string[], picked: string | undefined): string {
  return targets.length > 1 && picked && targets.includes(picked) ? picked : "all";
}

export function useRoomView(props: Props) {
  const { products, initial, scanPatch, restore, start, onRoom } = props;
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
  // Which tile is on which surface (`lib/surfaceTiles.ts`).
  const [tiles, setTiles] = useState<RoomTiles>(() => {
    const kept = restore ? restoreTiles(products, restore.layers) : {};
    return Object.keys(kept).length ? kept : { [initial.kind]: { all: laidAs(initial.product, initial.kind, undefined), own: {} } };
  });
  // The surface picked in the buttons, per kind: where the next tile goes ("all" unless said).
  const [picked, setPicked] = useState(() => startAt(tiles));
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

  // A different product picked in the catalogue (room kept): laid where the buttons say.
  const firstInitial = useRef(true);
  useEffect(() => {
    if (firstInitial.current) {
      firstInitial.current = false;
      return;
    }
    const there = targetsOf(room?.scan.surfaces ?? [], initial.kind);
    const where = pickedOf(there, picked[initial.kind]);
    setTiles((ts) => {
      const t = ts[initial.kind];
      const now = where === "all" ? overview(t, there).laid : tileOn(t, where);
      return { ...ts, [initial.kind]: layTile(t, where, laidAs(initial.product, initial.kind, now?.look)) };
    });
    setKind(initial.kind);
  }, [initial]);

  // The catalogue was read again (a product edited on the seller's page, somebody
  // signed in): the tiles laid keep a copy of their product, so give them the fresh one.
  useEffect(() => setTiles((ts) => freshProducts(ts, products)), [products]);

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
    if (room?.id === scanPatch.roomId) {
      // a wall fixed into a box (or back) is another surface now: its tile and its button go with it
      const carry = (ts: RoomTiles) => carryTile(ts, room.scan.surfaces, scanPatch.scan.surfaces, scanPatch.replaced);
      const { to } = carry({});
      if (to) {
        setTiles((ts) => carry(ts).tiles);
        setPicked((p) => (p[scanPatch.kind] === to.from ? { ...p, [scanPatch.kind]: to.to } : p));
      }
    }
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
      const link = roomLink(room.id, kind, storeTiles(tiles), skirting);
      // The seller's own page and the admin's are separate: do not steal their hash.
      if (here !== link && !here.startsWith("#seller") && !here.startsWith("#admin")) {
        window.history.replaceState(null, "", link);
      }
    } else if (here.startsWith("#room=")) {
      window.history.replaceState(null, "", window.location.pathname + window.location.search);
    }
  }, [room, tiles, kind, skirting]);

  const openId = room?.id ?? null;
  useEffect(() => onRoom?.(openId), [onRoom, openId]);

  const scanOk = room?.scan.status === "ok";
  const surfacesOf = (k: Kind): ScanSurface[] => (room ? room.scan.surfaces.filter((s) => s.kind === k) : []);

  const surfaces = useMemo(() => (room?.scan.status === "ok" ? room.scan.surfaces : null), [room?.scan]);
  // A surface that is gone (removed, or fixed into something else) takes its own tile with it.
  useEffect(() => {
    if (surfaces) setTiles((ts) => forScan(ts, surfaces));
  }, [surfaces]);

  // What to render: per kind that has surfaces in this photo, a layer for each tile on them.
  const composeLayers = useMemo(() => composeLayersOf(surfaces ?? [], tiles), [surfaces, tiles]);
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

  /** Another room: its walls are not this one's, so each kind goes on with one tile for all. */
  const newRoomTiles = useCallback(() => {
    setTiles((ts) => forNewRoom(ts, surfaces ?? []));
    setPicked({});
  }, [surfaces]);

  async function onPhoto(file: File | undefined, visit?: string) {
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
      if (visit) form.append("visit", visit); // the phone it came from gets the scanned room too
      if (seq !== photoSeq.current) return;
      setPhoto(URL.createObjectURL(blob));
      setRoom(null);
      newRoomTiles();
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
    void onPhoto(start.file, start.visit);
  }, [start]); // eslint-disable-line react-hooks/exhaustive-deps

  /** A room that is there already (a preset's copy): shown as a fresh upload would be. */
  const openRoom = useCallback((opened: Room) => {
    photoSeq.current++;
    setError(null);
    setComposeError(null);
    setPhoto(opened.image_url);
    setRoom(opened);
    newRoomTiles();
    setResult(null);
    setSkirting(true);
    setScanning(false);
    setPreparing(false);
    setTicket(null);
  }, [newRoomTiles]);

  /** The open room was saved as a preset, renamed, or taken off the presets. */
  const setRoomPreset = useCallback((preset: Room["preset"]) => setRoom((r) => (r ? { ...r, preset } : r)), []);

  function startOver() {
    photoSeq.current++;
    setPhoto(null);
    setRoom(null);
    newRoomTiles();
    setResult(null);
    setSkirting(true);
    setError(null);
    setComposeError(null);
    setScanning(false);
    setPreparing(false);
    setTicket(null);
  }

  const targets = surfaceTargets(surfacesOf(kind));
  const at = pickedOf(targets.map((t) => t.id), picked[kind]);
  const all = overview(tiles[kind], targets.map((t) => t.id));
  const active = at === "all" ? all.laid : tileOn(tiles[kind], at);
  /** the surfaces the buttons stand for now do not all have the same tile */
  const mixed = at === "all" && all.mixed;
  /** the settings they do not all have the same */
  const differs = at === "all" ? differing(tiles[kind], targets.map((t) => t.id)) : [];
  /** the kinds that have a tile on some surface */
  const laidKinds = ORDER.filter((k) => overview(tiles[k], targetsOf(room?.scan.surfaces ?? [], k)).laid);

  function selectTarget(target: string) {
    setPicked((p) => ({ ...p, [kind]: target }));
  }

  function pickProduct(p: Marble) {
    setTiles((ts) => ({ ...ts, [kind]: layTile(ts[kind], at, laidAs(p, kind, active?.look)) }));
  }

  /** Another look or slab edge where the buttons say: only the setting that was touched, so with
   *  all walls selected each keeps its tile and the rest of its own look. */
  function changeActive(change: { look?: Partial<Look>; edge?: Partial<EdgeSettings> }) {
    setTiles((ts) => ({ ...ts, [kind]: changeTile(ts[kind], at, change) }));
  }

  /** The tile taken off where the buttons say. */
  function removeTile() {
    const ids = targets.map((t) => t.id);
    setTiles((ts) => ({ ...ts, [kind]: takeOff(ts[kind], at, ids) }));
  }

  /** Back to the room as it was photographed: every tile taken off (the splits and the fixes stay). */
  function resetRoom() {
    setTiles({});
    setSkirting(true);
  }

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
  const firstOf = (ids: string[] | undefined) => kindSurfaces.find((s) => s.id === ids?.[0]);
  const pickedTarget = targets.find((t) => t.id === at);
  const fixTarget = targets.length === 1 ? firstOf(targets[0].surfaceIds) : firstOf(pickedTarget?.surfaceIds);
  const mustChooseFix = kind !== "floor" && targets.length > 0;
  useEffect(() => {
    setChoosingFix(false);
    setRemoveError(null);
  }, [kind, room]);
  // The surface being split: the only one of its kind, or the picked one; never a clad
  // object (one chip, several surfaces).
  const splitTarget = fixTarget && !fixTarget.group ? fixTarget : undefined;
  const pickedBox = !!fixTarget?.group || isGroupTarget(at);
  useEffect(() => {
    // a bare surface is not drawn, its parts' tiles neither: the Split button refuses it too
    if (splitting && !(splitTarget && active)) setSplitting(false);
  }, [splitting, splitTarget, active]);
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
    return !mixed && active?.product.id === id;
  }

  return {
    active,
    at,
    changeActive,
    choosingFix,
    cladNote,
    composeError,
    composing,
    error,
    firstOf,
    fixTarget,
    kind,
    kindSurfaces,
    laidKinds,
    maskVersion,
    differs,
    mixed,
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
    removeTarget,
    removeTile,
    removing,
    resetRoom,
    result,
    room,
    saveSplit,
    savingSplit,
    scanning,
    scanOk,
    selectedPart,
    selectTarget,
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
    user,
  };
}
