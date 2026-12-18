/**
 * The logic of the SellerConsole page: its requests, the state they feed, and what a click does.
 * The page itself (`pages/SellerConsole.tsx`) only renders what this hands it.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, ApiError, type EdgeProfile, type Finish, type Kind, type Marble, type TileDetails } from "../api";
import { useAuth } from "../auth";
import { isEdgeProfile } from "../lib/edgeProfiles";
import { collectionsOf, coloursOf, filterProducts, isFiltered, NO_FILTER, type ShopFilter, sizesOf } from "../lib/shopFilter";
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

/** The id of a product's card on the page (the confirmation's "Show it" jumps there). */
export function cardId(id: string): string {
  return `catalog-card-${id}`;
}

/** What the form says right under its buttons after a save, and the card it made. */
export interface Saved {
  text: string;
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

/** The finishes the shop can filter by. */
export const FINISH_FILTERS: { key: Finish; label: string }[] = [
  { key: "polished", label: "Polished" },
  { key: "honed", label: "Honed" },
  { key: "matte", label: "Matte" },
];

/** The sections the shop can filter by ("all" = every section). */
export const FILTERS: { key: Kind | "all"; label: string }[] = [
  { key: "all", label: "All" },
  { key: "floor", label: "Floor" },
  { key: "wall", label: "Wall" },
  { key: "countertop", label: "Countertop" },
];

export interface Props {
  /** The catalogue changed (the room view reloads its products). */
  onChange: () => void;
}

/** What the form is for: a new product, or one of the catalogue being changed. */
type Mode = "add" | "product";

export function useSellerConsole(props: Props) {
  const { onChange } = props;
  const { logout } = useAuth();
  const [marbles, setMarbles] = useState<Marble[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  // the sides are kept as the text the fields show: a number kept instead showed "0" once a
  // field was emptied, and typing then gave "0600"
  const [widthText, setWidthText] = useState(String(DEFAULT_WIDTH_MM));
  const [heightText, setHeightText] = useState(String(DEFAULT_HEIGHT_MM));
  const width = sideMm(widthText);
  const height = sideMm(heightText);
  const [finish, setFinish] = useState<Finish>("polished");
  const [colour, setColour] = useState("");
  const [collection, setCollection] = useState("");
  const [surfaces, setSurfaces] = useState<Kind[]>(["floor", "wall"]);
  // The thickness is kept twice: as the number that is sent, and as the text the
  // field shows (so it can be emptied and typed over).
  const [thickness, setThickness] = useState(DEFAULT_THICKNESS_MM);
  const [thicknessText, setThicknessText] = useState(String(DEFAULT_THICKNESS_MM));
  const [overhang, setOverhang] = useState(DEFAULT_OVERHANG_MM);
  const [overhangText, setOverhangText] = useState(String(DEFAULT_OVERHANG_MM));
  const [profile, setProfile] = useState<EdgeProfile>("square");
  const [mode, setMode] = useState<Mode>("add");
  const [target, setTarget] = useState<Marble | null>(null);
  // what the list is narrowed by: the section, the finish, the size and typed words
  const [filter, setFilter] = useState<Kind | "all">("all");
  const [finishFilter, setFinishFilter] = useState<Finish | "all">("all");
  const [sizeFilter, setSizeFilter] = useState("all");
  const [colourFilter, setColourFilter] = useState("all");
  const [collectionFilter, setCollectionFilter] = useState("all");
  const [query, setQuery] = useState("");
  // the drawer with the form (the plus button opens it; a product's Edit does too)
  const [formOpen, setFormOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState<Saved | null>(null);
  // the card "Show it" goes to, once the list shows it (the filter may first have to let it through)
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
      const all = await guarded(api.listMarbles);
      if (all) setMarbles(all);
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
    colour,
    collection: collection.trim(),
    surfaces: surfaces.join(","),
    thickness_mm: thicknessMm(),
    overhang_mm: overhangMm(),
    edge_profile: profile,
  });

  /** A new product: its photo (shrunk to what the server keeps) and its details, as a form for the API. */
  async function tileForm(): Promise<FormData> {
    const form = new FormData();
    form.append("image", await shrinkForUpload(file as File));
    const d = details();
    form.append("name", d.name || (file as File).name.replace(/\.[^.]+$/, ""));
    form.append("width_mm", String(d.width_mm));
    form.append("height_mm", String(d.height_mm));
    form.append("finish", d.finish as string);
    form.append("colour", d.colour as string);
    form.append("collection", d.collection as string);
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
    setColour("");
    setCollection("");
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

  /** Add the chosen photo, with its details, to the catalogue. */
  async function addProduct(e: React.FormEvent) {
    e.preventDefault();
    if (!file || surfaces.length === 0) return;
    setBusy(true);
    setError(null);
    try {
      const form = await tileForm();
      const made = await guarded(() => api.createMarble(form));
      if (made) {
        resetForm();
        setFormOpen(false);
        setSaved({ text: `Added "${made.name}" to the catalog.`, id: made.id });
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
      const updated = await guarded(() => api.updateMarble(target.id, details()));
      if (updated && photo) {
        const withPhoto = await guarded(() => api.replaceMarblePhoto(target.id, photo, corners));
        if (withPhoto) setMarbles((ms) => ms.map((m) => (m.id === withPhoto.id ? withPhoto : m)));
      } else if (updated) {
        setMarbles((ms) => ms.map((m) => (m.id === updated.id ? updated : m)));
      }
      if (updated) {
        resetForm();
        setFormOpen(false);
        setSaved({ text: `Saved the changes to "${updated.name}".`, id: updated.id });
      }
      load();
      onChange();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  /** Change a product in the catalogue: its details in the form, to change them there. The
   *  form is scrolled into view (on a phone the card's button is far below it, and nothing
   *  near the button changed). */
  function startEditProduct(m: Marble) {
    setFile(null);
    clearScan();
    setSaved(null);
    setName(m.name);
    setWidthText(String(m.width_mm));
    setHeightText(String(m.height_mm));
    setFinish(m.finish);
    setColour(m.colour ?? "");
    setCollection(m.collection ?? "");
    setSurfaces(m.surfaces);
    setThicknessMm(m.thickness_mm, DEFAULT_THICKNESS_MM);
    setOverhangMm(m.overhang_mm, DEFAULT_OVERHANG_MM);
    setProfile(edgeProfileOf(m.edge_profile));
    setTarget(m);
    setMode("product");
    setError(null);
    setFormOpen(true);
  }

  /** The plus button: the drawer, with an empty form for a new tile. */
  function openAdd() {
    resetForm();
    setError(null);
    setFormOpen(true);
  }

  /** The drawer's cross or Cancel: what was typed there is dropped. */
  function closeForm() {
    resetForm();
    setError(null);
    setFormOpen(false);
  }

  function clearFilters() {
    setFilter(NO_FILTER.section);
    setFinishFilter(NO_FILTER.finish);
    setSizeFilter(NO_FILTER.size);
    setColourFilter(NO_FILTER.colour);
    setCollectionFilter(NO_FILTER.collection);
    setQuery(NO_FILTER.query);
  }

  /** "Show it": the card of the last save, with every section shown so it is there. */
  function showSaved() {
    if (!saved) return;
    clearFilters();
    setJump(saved);
  }

  // the jump happens once the list is drawn with the card in it
  useEffect(() => {
    if (!jump) return;
    const card = document.getElementById(cardId(jump.id));
    if (!card) return; // the list is still being read: this runs again when it changes
    card.scrollIntoView?.({ behavior: "smooth", block: "center" });
    card.focus?.({ preventScroll: true });
    setJump(null);
  }, [jump, marbles, filter, finishFilter, sizeFilter, colourFilter, collectionFilter, query]);

  async function remove(m: Marble) {
    if (!window.confirm(`Delete "${m.name}" from the catalog? This cannot be undone.`)) return;
    try {
      if (await guarded(() => api.deleteMarble(m.id))) {
        if (target?.id === m.id) closeForm();
        load();
        onChange();
      }
    } catch (err) {
      setError((err as Error).message);
    }
  }

  const title = mode === "product" ? "Edit the product" : "Add a tile";
  const hint =
    mode === "product"
      ? "Change the product in the catalog. A new photo replaces the old one."
      : "Photograph one slab or tile, or choose a photo of it. The background is removed and the tile straightened. The size sets how big the pattern appears in rooms.";
  // The photo the form shows: the one just picked, or the product's own.
  const shownImage = scanPreview ?? preview ?? (mode === "product" && target ? target.image_url : null);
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

  /** The products that pass the filter. */
  const current: ShopFilter = { section: filter, finish: finishFilter, size: sizeFilter, colour: colourFilter, collection: collectionFilter, query };
  const shownMarbles = filterProducts(marbles, current);
  const sizes = sizesOf(marbles);
  const colours = coloursOf(marbles);
  const collections = collectionsOf(marbles);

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
    finishFilter,
    sizeFilter,
    colourFilter,
    collectionFilter,
    setColourFilter,
    setCollectionFilter,
    colours,
    collections,
    colour,
    collection,
    setColour,
    setCollection,
    query,
    sizes,
    formOpen,
    openAdd,
    closeForm,
    clearFilters,
    filtered: isFiltered(current),
    setFinishFilter,
    setSizeFilter,
    setQuery,
    finish,
    height,
    hint,
    marbles,
    mode,
    name,
    overhangMm,
    overhangText,
    profile,
    addProduct,
    remove,
    resetForm,
    saveProduct,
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
    shownImage,
    shownMarbles,
    startEditProduct,
    stepOverhang,
    stepThickness,
    surfaces,
    thicknessMm,
    thicknessText,
    title,
    toggleSurface,
    width,
  };
}
