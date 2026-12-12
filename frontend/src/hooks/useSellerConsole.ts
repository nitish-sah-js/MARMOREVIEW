/**
 * The logic of the SellerConsole page: its requests, the state they feed, and what a click does.
 * The page itself (`pages/SellerConsole.tsx`) only renders what this hands it.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, type EdgeProfile, type Finish, type Kind, type Marble, type SavedTile, type ShopEvent, type TileDetails } from "../api";
import { useAuth } from "../auth";
import { isEdgeProfile } from "../lib/edgeProfiles";
import { shrinkForUpload } from "../lib/image";
import { aspectDisagrees, type Corners, ratioText } from "../lib/tileOutline";
import { type ScanResult, useTileScan } from "./useTileScan";

export const SURFACES: Kind[] = ["floor", "wall", "countertop"];

/** The common overhangs the shop offers. */
export const OVERHANG_PRESETS = [0, 10, 20, 30, 40];

/** The thickness and overhang limits accepted by the API. */
export const MIN_THICKNESS_MM = 12;
export const MAX_THICKNESS_MM = 100;
const DEFAULT_THICKNESS_MM = 20;
export const MIN_OVERHANG_MM = 0;
export const MAX_OVERHANG_MM = 40;
const DEFAULT_OVERHANG_MM = 20;
/** Direct entry keeps fractional-millimetre precision; the +/- buttons move 1 mm. */
export const MM_INPUT_STEP = "any";
/** The thicknesses the shop sells most of. */
export const THICKNESS_PRESETS = [12, 20, 30, 40, 60];

/** The sides a tile may have (the fields' own limits). */
export const MIN_SIDE_MM = 50;
export const MAX_SIDE_MM = 5000;
const DEFAULT_WIDTH_MM = 1200;
const DEFAULT_HEIGHT_MM = 600;

/** A side typed in a field, as a number; null while it is empty, not a number or out of range. */
export function sideMm(text: string): number | null {
  const t = text.trim();
  if (t === "") return null;
  const n = Number(t);
  return Number.isFinite(n) && n >= MIN_SIDE_MM && n <= MAX_SIDE_MM ? n : null;
}

/** Where a saved tile went: the seller's own tiles, or the catalogue. */
export type Shelf = "tiles" | "catalog";

/** The id of a tile's card on the page (the confirmation's "Show it" jumps there). */
export function cardId(shelf: Shelf, id: string): string {
  return `${shelf}-card-${id}`;
}

/** What the form says right under its buttons after a save, and the card it made. */
export interface Saved {
  text: string;
  shelf: Shelf;
  id: string;
}

/** A millimetre value the control can hold. Fractional product values survive. */
function clampMm(mm: number, min: number, max: number, fallback: number): number {
  if (!Number.isFinite(mm)) return fallback;
  return Math.min(max, Math.max(min, mm));
}

/** The corner a product keeps: its own (any profile the render knows), square
 *  only when it has none. (Anything but "eased" used to become square, so editing
 *  a bullnose product would have saved it as square.) */
function edgeProfileOf(profile: EdgeProfile | undefined): EdgeProfile {
  return isEdgeProfile(profile) ? profile : "square";
}

/** The sections the shop can filter by ("all" = every section). */
export const FILTERS: { key: Kind | "all"; label: string }[] = [
  { key: "all", label: "All" },
  { key: "floor", label: "Floor" },
  { key: "wall", label: "Wall" },
  { key: "countertop", label: "Countertop" },
];

export interface Props {
  /** The catalogue changed (the customer side reloads its products). */
  onChange: () => void;
}

/** What the form is for: a new tile, a saved one being edited, one being published,
 *  or a product in the catalogue being changed. */
type Mode = "add" | "edit" | "publish" | "product";

export function useSellerConsole(props: Props) {
  const { onChange } = props;
  const { logout } = useAuth();
  const [marbles, setMarbles] = useState<Marble[]>([]);
  const [tiles, setTiles] = useState<SavedTile[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  // the sides are kept as the text the fields show: a number kept instead showed "0" once a
  // field was emptied, and typing then gave "0600"
  const [widthText, setWidthText] = useState(String(DEFAULT_WIDTH_MM));
  const [heightText, setHeightText] = useState(String(DEFAULT_HEIGHT_MM));
  const width = sideMm(widthText);
  const height = sideMm(heightText);
  const [finish, setFinish] = useState<Finish>("polished");
  const [surfaces, setSurfaces] = useState<Kind[]>(["floor", "wall"]);
  // The thickness is kept twice: as the number that is sent, and as the text the
  // field shows (so it can be emptied and typed over).
  const [thickness, setThickness] = useState(DEFAULT_THICKNESS_MM);
  const [thicknessText, setThicknessText] = useState(String(DEFAULT_THICKNESS_MM));
  const [overhang, setOverhang] = useState(DEFAULT_OVERHANG_MM);
  const [overhangText, setOverhangText] = useState(String(DEFAULT_OVERHANG_MM));
  const [profile, setProfile] = useState<EdgeProfile>("square");
  const [mode, setMode] = useState<Mode>("add");
  const [target, setTarget] = useState<SavedTile | Marble | null>(null);
  const [filter, setFilter] = useState<Kind | "all">("all");
  const [history, setHistory] = useState<ShopEvent[]>([]);
  const [showHistory, setShowHistory] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<Saved | null>(null);
  // the card "Show it" goes to, once the lists show it (the filter may first have to let it through)
  const [jump, setJump] = useState<Saved | null>(null);
  const formRef = useRef<HTMLFormElement>(null);
  const preview = useMemo(() => (file ? URL.createObjectURL(file) : null), [file]);
  useEffect(() => () => {
    if (preview) URL.revokeObjectURL(preview);
  }, [preview]);
  // The tile scan: the tile's corners in the photo (null: the photo is used as it is), the
  // server's small picture of the tile cut out, the shape the photo shows, and its sharpness.
  const [corners, setCorners] = useState<Corners | null>(null);
  const [scanPreview, setScanPreview] = useState<string | null>(null);
  const [photoAspect, setPhotoAspect] = useState<number | null>(null);
  const [sharp, setSharp] = useState<boolean | null>(null);
  useEffect(() => () => {
    if (scanPreview) URL.revokeObjectURL(scanPreview);
  }, [scanPreview]);

  function clearScan() {
    // a detection still on its way belongs to the photo being left: its answer must not
    // reopen the scanner over whatever the form does next
    scan.close();
    setCorners(null);
    setScanPreview(null);
    setPhotoAspect(null);
    setSharp(null);
  }

  const scan = useTileScan((r: ScanResult) => {
    setFile(r.file);
    setCorners(r.corners);
    setScanPreview(r.previewUrl);
    setPhotoAspect(r.aspect);
    setSharp(r.sharp);
  });

  /** A photo picked in the form: used as it is, unless a tile is found in it to cut out. */
  function pickFile(chosen: File | null) {
    setFile(chosen);
    setSaved(null);
    clearScan();
    if (chosen) void scan.offer(chosen);
  }

  /** Runs a request; a 401 means the session is gone (the page asks to sign in). */
  const guarded = useCallback(async <T,>(run: () => Promise<T>): Promise<T | undefined> => {
    try {
      return await run();
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) {
        setError("Your session has ended. Sign in again.");
        await logout();
        return undefined;
      }
      throw e;
    }
  }, [logout]);

  const load = useCallback(async () => {
    try {
      const [all, mine] = await Promise.all([guarded(api.listMarbles), guarded(api.listSavedTiles)]);
      if (all) setMarbles(all);
      if (mine) setTiles(mine);
    } catch (e) {
      setError(`Cannot load the catalogue: ${(e as Error).message}`);
    }
  }, [guarded]);
  useEffect(() => {
    load();
  }, [load]);

  /** Sets the thickness (and what the field shows). */
  function setThicknessMm(mm: number, fallback: number = thickness) {
    const v = clampMm(mm, MIN_THICKNESS_MM, MAX_THICKNESS_MM, fallback);
    setThickness(v);
    setThicknessText(String(v));
  }

  /** The thickness the field shows, as a number (the last good one if the text is empty). */
  function thicknessInField(): number {
    const text = thicknessText.trim();
    const n = Number(text);
    return text !== "" && Number.isFinite(n) ? n : thickness;
  }

  /** The thickness as it is used: the field's value, held inside the control's range. */
  function thicknessMm(): number {
    return clampMm(thicknessInField(), MIN_THICKNESS_MM, MAX_THICKNESS_MM, thickness);
  }

  /** One millimetre thinner or thicker. */
  function stepThickness(delta: number) {
    setThicknessMm(Number((thicknessInField() + delta).toFixed(2)));
  }

  /** What the field shows when it is left: a thickness the control can hold. */
  function commitThickness() {
    const text = thicknessText.trim();
    if (text === "") {
      setThicknessText(String(thickness));
      return;
    }
    setThicknessMm(Number(text));
  }

  /** Sets the overhang (and what the field shows). */
  function setOverhangMm(mm: number, fallback: number = overhang) {
    const v = clampMm(mm, MIN_OVERHANG_MM, MAX_OVERHANG_MM, fallback);
    setOverhang(v);
    setOverhangText(String(v));
  }

  /** The overhang the field shows, as a number (the last good one if empty). */
  function overhangInField(): number {
    const text = overhangText.trim();
    const n = Number(text);
    return text !== "" && Number.isFinite(n) ? n : overhang;
  }

  /** The overhang as used: the field's value, held inside the API's range. */
  function overhangMm(): number {
    return clampMm(overhangInField(), MIN_OVERHANG_MM, MAX_OVERHANG_MM, overhang);
  }

  /** One millimetre less or more overhang. */
  function stepOverhang(delta: number) {
    setOverhangMm(Number((overhangInField() + delta).toFixed(2)));
  }

  /** Commit the overhang when its field is left. */
  function commitOverhang() {
    const text = overhangText.trim();
    if (text === "") {
      setOverhangText(String(overhang));
      return;
    }
    setOverhangMm(Number(text));
  }

  /** The form's details, as the API takes them (only sent while the sides are valid: `canSave`). */
  const details = (): TileDetails => ({
    name: name.trim(),
    width_mm: width ?? DEFAULT_WIDTH_MM,
    height_mm: height ?? DEFAULT_HEIGHT_MM,
    finish,
    surfaces: surfaces.join(","),
    thickness_mm: thicknessMm(),
    overhang_mm: overhangMm(),
    edge_profile: profile,
  });

  /** A new tile: its photo (shrunk to what the server keeps) and its details, as a form for the API. */
  async function tileForm(): Promise<FormData> {
    const form = new FormData();
    form.append("image", await shrinkForUpload(file as File));
    const d = details();
    form.append("name", d.name || (file as File).name.replace(/\.[^.]+$/, ""));
    form.append("width_mm", String(d.width_mm));
    form.append("height_mm", String(d.height_mm));
    form.append("finish", d.finish as string);
    form.append("surfaces", d.surfaces as string);
    form.append("thickness_mm", String(d.thickness_mm));
    form.append("overhang_mm", String(d.overhang_mm));
    form.append("edge_profile", d.edge_profile as string);
    if (corners) form.append("corners", JSON.stringify(corners));
    return form;
  }

  function resetForm() {
    setFile(null);
    clearScan();
    setSaved(null);
    setName("");
    setWidthText(String(DEFAULT_WIDTH_MM));
    setHeightText(String(DEFAULT_HEIGHT_MM));
    setFinish("polished");
    setSurfaces(["floor", "wall"]);
    setThicknessMm(DEFAULT_THICKNESS_MM);
    setOverhangMm(DEFAULT_OVERHANG_MM);
    setProfile("square");
    setMode("add");
    setTarget(null);
  }

  /** The sections a tile is offered for: one or more. */
  function toggleSurface(s: Kind) {
    setSurfaces((cur) => (cur.includes(s) ? cur.filter((x) => x !== s) : [...cur, s]));
  }

  /** Add the chosen photo to the customers' catalogue. */
  async function publish(e: React.FormEvent) {
    e.preventDefault();
    if (!file || surfaces.length === 0) return;
    setBusy(true);
    setError(null);
    try {
      const form = await tileForm();
      const made = await guarded(() => api.createMarble(form));
      if (made) {
        resetForm();
        setSaved({ text: `Added "${made.name}" to the catalog.`, shelf: "catalog", id: made.id });
        load();
        onChange();
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  /** Keep the chosen photo in the shop's own library, to use it another time. */
  async function saveToLibrary(e: React.FormEvent) {
    e.preventDefault();
    if (!file || surfaces.length === 0) return;
    setBusy(true);
    setError(null);
    try {
      const form = await tileForm();
      const made = await guarded(() => api.createSavedTile(form));
      if (made) {
        resetForm();
        setSaved({ text: `Saved "${made.name}" to your tiles.`, shelf: "tiles", id: made.id });
        load();
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  /** Change a saved tile (and, with a new photo, its picture too). */
  async function saveEdit(e: React.FormEvent) {
    e.preventDefault();
    if (!target) return;
    setBusy(true);
    setError(null);
    try {
      const photo = file ? await shrinkForUpload(file) : null;
      const updated = await guarded(() => api.updateSavedTile((target as SavedTile).id, details()));
      if (updated && photo) {
        const withPhoto = await guarded(() => api.replaceSavedTilePhoto((target as SavedTile).id, photo, corners));
        if (withPhoto) setTiles((ts) => ts.map((t) => (t.id === withPhoto.id ? withPhoto : t)));
      } else if (updated) {
        setTiles((ts) => ts.map((t) => (t.id === updated.id ? updated : t)));
      }
      if (updated) {
        resetForm();
        setSaved({ text: `Saved the changes to "${updated.name}".`, shelf: "tiles", id: updated.id });
      }
      load();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  /** Put a saved tile into the catalogue (its photo is copied, the saved tile stays). */
  async function publishSaved(e: React.FormEvent) {
    e.preventDefault();
    if (!target) return;
    setBusy(true);
    setError(null);
    try {
      const made = await guarded(() => api.publishSavedTile((target as SavedTile).id, details()));
      if (made) {
        resetForm();
        setSaved({ text: `Added "${made.name}" to the catalog.`, shelf: "catalog", id: made.id });
        load();
        onChange();
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  /** Change a product in the catalogue (its details, and with a new photo its picture). */
  async function saveProduct(e: React.FormEvent) {
    e.preventDefault();
    if (!target) return;
    setBusy(true);
    setError(null);
    try {
      const photo = file ? await shrinkForUpload(file) : null;
      const updated = await guarded(() => api.updateMarble((target as Marble).id, details()));
      if (updated && photo) {
        const withPhoto = await guarded(() => api.replaceMarblePhoto((target as Marble).id, photo, corners));
        if (withPhoto) setMarbles((ms) => ms.map((m) => (m.id === withPhoto.id ? withPhoto : m)));
      } else if (updated) {
        setMarbles((ms) => ms.map((m) => (m.id === updated.id ? updated : m)));
      }
      if (updated) {
        resetForm();
        setSaved({ text: `Saved the changes to "${updated.name}".`, shelf: "catalog", id: updated.id });
      }
      load();
      onChange();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  /** A tile's details in the form, to change them there; the form is scrolled into view (on a
   *  phone the card's button is far below it, and nothing near the button changed). */
  function fill(t: SavedTile | Marble, next: Mode) {
    setFile(null);
    clearScan();
    setSaved(null);
    setName(t.name);
    setWidthText(String(t.width_mm));
    setHeightText(String(t.height_mm));
    setFinish(t.finish);
    setSurfaces(t.surfaces);
    setThicknessMm(t.thickness_mm, DEFAULT_THICKNESS_MM);
    setOverhangMm(t.overhang_mm, DEFAULT_OVERHANG_MM);
    setProfile(edgeProfileOf(t.edge_profile));
    setTarget(t);
    setMode(next);
    setError(null);
    formRef.current?.scrollIntoView?.({ behavior: "smooth", block: "start" });
  }

  /** Edit a saved tile: its details in the form. */
  const startEdit = (t: SavedTile) => fill(t, "edit");

  /** Put a saved tile in the catalogue: its details in the form, to change them there. */
  const startPublish = (t: SavedTile) => fill(t, "publish");

  /** Change a product in the catalogue: its details in the form. */
  const startEditProduct = (m: Marble) => fill(m, "product");

  /** "Show it": the card the last save made, with every section shown so it is there. */
  function showSaved() {
    if (!saved) return;
    setFilter("all");
    setJump(saved);
  }

  // the jump happens once the lists are drawn with the card in them
  useEffect(() => {
    if (!jump) return;
    const card = document.getElementById(cardId(jump.shelf, jump.id));
    if (!card) return; // the lists are still being read: this runs again when they change
    card.scrollIntoView?.({ behavior: "smooth", block: "center" });
    card.focus?.({ preventScroll: true });
    setJump(null);
  }, [jump, marbles, tiles, filter]);

  /** The shop's history: what it changed on its photos. */
  async function toggleHistory() {
    const next = !showHistory;
    setShowHistory(next);
    if (!next) return;
    try {
      const h = await guarded(api.listSellerHistory);
      if (h) setHistory(h);
    } catch (err) {
      setError((err as Error).message);
    }
  }

  async function removeHistory(h: ShopEvent) {
    if (!window.confirm(`Delete this line of the history ("${h.what}")? Only the line goes, not the photo.`)) return;
    try {
      if (await guarded(() => api.deleteHistory(h.id))) setHistory((all) => all.filter((x) => x.id !== h.id));
    } catch (err) {
      setError((err as Error).message);
    }
  }

  async function removeTile(t: SavedTile) {
    if (!window.confirm(`Forget the saved tile "${t.name}"? The catalog keeps its own copy.`)) return;
    try {
      if (await guarded(() => api.deleteSavedTile(t.id))) {
        if (target?.id === t.id) resetForm();
        load();
      }
    } catch (err) {
      setError((err as Error).message);
    }
  }

  async function remove(m: Marble) {
    if (!window.confirm(`Delete "${m.name}" from the catalog? This cannot be undone.`)) return;
    try {
      if (await guarded(() => api.deleteMarble(m.id))) {
        if (target?.id === m.id) resetForm();
        load();
        onChange();
      }
    } catch (err) {
      setError((err as Error).message);
    }
  }

  const editing = mode !== "add";
  const title =
    mode === "edit" ? "Edit the saved tile" : mode === "publish" ? "Add to the catalog" : mode === "product" ? "Edit the product" : "Add a tile";
  const hint =
    mode === "edit"
      ? "Change what is stored. A new photo replaces the old one."
      : mode === "publish"
        ? "The saved tile keeps its own details; the catalog gets this one."
        : mode === "product"
          ? "Change the product in the catalog. A new photo replaces the old one."
          : "Photograph one slab or tile, or choose a photo of it. The background is removed and the tile straightened. The size sets how big the pattern appears in rooms.";
  // The photo the form shows: the one just picked, or the tile's own.
  const shownImage = scanPreview ?? preview ?? (editing && target ? target.image_url : null);
  const scanned = corners !== null;
  const sideNote =
    width === null || height === null
      ? `Type the width and the height in millimetres, from ${MIN_SIDE_MM} to ${MAX_SIDE_MM}.`
      : null;
  const sizeNote =
    corners && photoAspect && width !== null && height !== null && aspectDisagrees(photoAspect, width, height)
      ? `The photo looks about ${ratioText(photoAspect)}, but the size typed is ${ratioText(width / height)}. Check the width and the height.`
      : null;
  const blurNote =
    corners && sharp === false ? "This photo looks blurred: the tile will look soft in a room. Take it again if you can." : null;
  const canSave = surfaces.length > 0 && width !== null && height !== null && (mode === "add" ? !!file : true);

  /** The tiles of a section (the filter). */
  const inSection = <T extends { surfaces: Kind[] }>(list: T[]) =>
    filter === "all" ? list : list.filter((t) => t.surfaces.includes(filter));
  const shownTiles = inSection(tiles);
  const shownMarbles = inSection(marbles);

  return {
    busy,
    canSave,
    formRef,
    saved,
    showSaved,
    sideNote,
    widthText,
    heightText,
    setWidthText,
    setHeightText,
    commitOverhang,
    commitThickness,
    error,
    filter,
    finish,
    height,
    hint,
    history,
    marbles,
    mode,
    name,
    overhangMm,
    overhangText,
    profile,
    publish,
    publishSaved,
    remove,
    removeHistory,
    removeTile,
    resetForm,
    saveEdit,
    saveProduct,
    saveToLibrary,
    pickFile,
    scan,
    scanned,
    sizeNote,
    blurNote,
    setFilter,
    setFinish,
    setName,
    setOverhangMm,
    setOverhangText,
    setProfile,
    setThicknessMm,
    setThicknessText,
    showHistory,
    shownImage,
    shownMarbles,
    shownTiles,
    startEdit,
    startEditProduct,
    startPublish,
    stepOverhang,
    stepThickness,
    surfaces,
    thicknessMm,
    thicknessText,
    tiles,
    title,
    toggleHistory,
    toggleSurface,
    width,
  };
}
