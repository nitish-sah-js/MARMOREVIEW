import { useCallback, useEffect, useMemo, useState } from "react";
import {
  api,
  ApiError,
  type EdgeProfile,
  type Finish,
  type Kind,
  type Marble,
  type SavedTile,
  type ShopEvent,
  type Surface,
  type TileDetails,
} from "../api";
import { useAuth } from "../auth";
import { EdgeProfilePreview, edgeSummary } from "../components/EdgeProfilePreview";
import { ProfilePanel } from "../components/ProfilePanel";
import { tileLink } from "../lib/restore";
import { EDGE_PROFILES, isEdgeProfile } from "../lib/edgeProfiles";
import { DeleteCross } from "../components/DeleteCross";

const SURFACES: Surface[] = ["floor", "wall", "countertop"];

/** The common overhangs the shop offers. */
const OVERHANG_PRESETS = [0, 10, 20, 30, 40];

/** The thickness and overhang limits accepted by the API. */
const MIN_THICKNESS_MM = 12;
const MAX_THICKNESS_MM = 100;
const DEFAULT_THICKNESS_MM = 20;
const MIN_OVERHANG_MM = 0;
const MAX_OVERHANG_MM = 40;
const DEFAULT_OVERHANG_MM = 20;
/** Direct entry keeps fractional-millimetre precision; the +/- buttons move 1 mm. */
const MM_INPUT_STEP = "any";
/** The thicknesses the shop sells most of. */
const THICKNESS_PRESETS = [12, 20, 30, 40, 60];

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
const FILTERS: { key: Kind | "all"; label: string }[] = [
  { key: "all", label: "All" },
  { key: "floor", label: "Floor" },
  { key: "wall", label: "Wall" },
  { key: "countertop", label: "Countertop" },
];

interface Props {
  /** The catalogue changed (the customer side reloads its products). */
  onChange: () => void;
}

/** What the form is for: a new tile, a saved one being edited, one being published,
 *  or a product in the catalogue being changed. */
type Mode = "add" | "edit" | "publish" | "product";

/** Seller side (at #seller): the seller's own catalogue and their own tile library.
 *  Nobody else sees them - not another seller, not a visitor. */
export function SellerConsole({ onChange }: Props) {
  const { logout } = useAuth();
  const [marbles, setMarbles] = useState<Marble[]>([]);
  const [tiles, setTiles] = useState<SavedTile[]>([]);
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  const [width, setWidth] = useState(1200);
  const [height, setHeight] = useState(600);
  const [finish, setFinish] = useState<Finish>("polished");
  const [surfaces, setSurfaces] = useState<Surface[]>(["floor", "wall"]);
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
  const preview = useMemo(() => (file ? URL.createObjectURL(file) : null), [file]);
  useEffect(() => () => {
    if (preview) URL.revokeObjectURL(preview);
  }, [preview]);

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

  /** The form's details, as the API takes them. */
  const details = (): TileDetails => ({
    name: name.trim(),
    width_mm: width,
    height_mm: height,
    finish,
    surfaces: surfaces.join(","),
    thickness_mm: thicknessMm(),
    overhang_mm: overhangMm(),
    edge_profile: profile,
  });

  /** A new tile: its photo and its details, as a form for the API. */
  function tileForm(): FormData {
    const form = new FormData();
    form.append("image", file as File);
    const d = details();
    form.append("name", d.name || (file as File).name.replace(/\.[^.]+$/, ""));
    form.append("width_mm", String(d.width_mm));
    form.append("height_mm", String(d.height_mm));
    form.append("finish", d.finish as string);
    form.append("surfaces", d.surfaces as string);
    form.append("thickness_mm", String(d.thickness_mm));
    form.append("overhang_mm", String(d.overhang_mm));
    form.append("edge_profile", d.edge_profile as string);
    return form;
  }

  function resetForm() {
    setFile(null);
    setName("");
    setWidth(1200);
    setHeight(600);
    setFinish("polished");
    setSurfaces(["floor", "wall"]);
    setThicknessMm(DEFAULT_THICKNESS_MM);
    setOverhangMm(DEFAULT_OVERHANG_MM);
    setProfile("square");
    setMode("add");
    setTarget(null);
  }

  /** The sections a tile is offered for: one or more. */
  function toggleSurface(s: Surface) {
    setSurfaces((cur) => (cur.includes(s) ? cur.filter((x) => x !== s) : [...cur, s]));
  }

  /** Add the chosen photo to the customers' catalogue. */
  async function publish(e: React.FormEvent) {
    e.preventDefault();
    if (!file || surfaces.length === 0) return;
    setBusy(true);
    setError(null);
    try {
      if (await guarded(() => api.createMarble(tileForm()))) {
        resetForm();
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
      if (await guarded(() => api.createSavedTile(tileForm()))) {
        resetForm();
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
      const updated = await guarded(() => api.updateSavedTile((target as SavedTile).id, details()));
      if (updated && file) {
        const withPhoto = await guarded(() => api.replaceSavedTilePhoto((target as SavedTile).id, file));
        if (withPhoto) setTiles((ts) => ts.map((t) => (t.id === withPhoto.id ? withPhoto : t)));
      } else if (updated) {
        setTiles((ts) => ts.map((t) => (t.id === updated.id ? updated : t)));
      }
      if (updated) resetForm();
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
      if (await guarded(() => api.publishSavedTile((target as SavedTile).id, details()))) {
        resetForm();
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
      const updated = await guarded(() => api.updateMarble((target as Marble).id, details()));
      if (updated && file) {
        const withPhoto = await guarded(() => api.replaceMarblePhoto((target as Marble).id, file));
        if (withPhoto) setMarbles((ms) => ms.map((m) => (m.id === withPhoto.id ? withPhoto : m)));
      } else if (updated) {
        setMarbles((ms) => ms.map((m) => (m.id === updated.id ? updated : m)));
      }
      if (updated) resetForm();
      load();
      onChange();
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  /** Edit a saved tile: its details in the form. */
  function startEdit(t: SavedTile) {
    setFile(null);
    setName(t.name);
    setWidth(t.width_mm);
    setHeight(t.height_mm);
    setFinish(t.finish);
    setSurfaces(t.surfaces);
    setThicknessMm(t.thickness_mm, DEFAULT_THICKNESS_MM);
    setOverhangMm(t.overhang_mm, DEFAULT_OVERHANG_MM);
    setProfile(edgeProfileOf(t.edge_profile));
    setTarget(t);
    setMode("edit");
    setError(null);
  }

  /** Put a saved tile in the catalogue: its details in the form, to change them there. */
  function startPublish(t: SavedTile) {
    setFile(null);
    setName(t.name);
    setWidth(t.width_mm);
    setHeight(t.height_mm);
    setFinish(t.finish);
    setSurfaces(t.surfaces);
    setThicknessMm(t.thickness_mm, DEFAULT_THICKNESS_MM);
    setOverhangMm(t.overhang_mm, DEFAULT_OVERHANG_MM);
    setProfile(edgeProfileOf(t.edge_profile));
    setTarget(t);
    setMode("publish");
    setError(null);
  }

  /** Change a product in the catalogue: its details in the form. */
  function startEditProduct(m: Marble) {
    setFile(null);
    setName(m.name);
    setWidth(m.width_mm);
    setHeight(m.height_mm);
    setFinish(m.finish);
    setSurfaces(m.surfaces);
    setThicknessMm(m.thickness_mm, DEFAULT_THICKNESS_MM);
    setOverhangMm(m.overhang_mm, DEFAULT_OVERHANG_MM);
    setProfile(edgeProfileOf(m.edge_profile));
    setTarget(m);
    setMode("product");
    setError(null);
  }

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
    mode === "edit" ? "Edit the saved tile" : mode === "publish" ? "Add to the catalog" : mode === "product" ? "Edit the product" : "Add a marble";
  const hint =
    mode === "edit"
      ? "Change what is stored. A new photo replaces the old one."
      : mode === "publish"
        ? "The saved tile keeps its own details; the catalog gets this one."
        : mode === "product"
          ? "Change the product in the catalog. A new photo replaces the old one."
          : "Upload a straight, evenly lit photo of one slab or tile. The size sets how big the pattern appears in rooms.";
  // The photo the form shows: the one just picked, or the tile's own.
  const shownImage = preview ?? (editing && target ? target.image_url : null);
  const canSave = surfaces.length > 0 && (mode === "add" ? !!file : true);

  /** The tiles of a section (the filter). */
  const inSection = <T extends { surfaces: Surface[] }>(list: T[]) =>
    filter === "all" ? list : list.filter((t) => t.surfaces.includes(filter));
  const shownTiles = inSection(tiles);
  const shownMarbles = inSection(marbles);

  return (
    <div className="shop">
      <form
        className="panel shop-form"
        onSubmit={mode === "edit" ? saveEdit : mode === "publish" ? publishSaved : mode === "product" ? saveProduct : publish}
      >
        <h2>{title}</h2>
        <p className="hint">{hint}</p>
        <label className="drop">
          {shownImage ? (
            <img src={shownImage} alt="Selected marble" />
          ) : (
            <span>Choose slab photo</span>
          )}
          <input
            type="file"
            accept="image/*"
            onChange={(e) => {
              const chosen = e.target.files?.[0] ?? null;
              // The browser would put the file back into the input on a reload;
              // the preview comes from the state, so the input can be emptied.
              e.target.value = "";
              setFile(chosen);
            }}
            disabled={mode === "publish"}
          />
        </label>
        <label>
          Name
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Statuario White" />
        </label>
        <div className="row">
          <label>
            Width (mm)
            <input type="number" min={50} max={5000} value={width} onChange={(e) => setWidth(Number(e.target.value))} />
          </label>
          <label>
            Height (mm)
            <input type="number" min={50} max={5000} value={height} onChange={(e) => setHeight(Number(e.target.value))} />
          </label>
        </div>
        <label>
          Finish
          <select value={finish} onChange={(e) => setFinish(e.target.value as Finish)}>
            <option value="polished">Polished (glossy)</option>
            <option value="honed">Honed (satin)</option>
            <option value="matte">Matte</option>
          </select>
        </label>
        <div className="section-picker">
          <span className="hint">Offered for (one or more)</span>
          <div className="seg-buttons">
            {SURFACES.map((s) => (
              <button
                type="button"
                key={s}
                className={surfaces.includes(s) ? "active" : ""}
                onClick={() => toggleSurface(s)}
              >
                {s}
              </button>
            ))}
          </div>
        </div>
        {surfaces.length === 0 && <p className="hint warn">A tile must be offered for at least one section.</p>}
        {surfaces.includes("countertop") && (
          <div className="edge-fields">
            <span className="hint">The slab's edge (how it reads in a room)</span>
            <div className="edge-measure-field">
              <label htmlFor="slab-thickness">Thickness (mm)</label>
              <div className="stepper">
                <button
                  type="button"
                  onClick={() => stepThickness(-1)}
                  disabled={thicknessMm() <= MIN_THICKNESS_MM}
                  aria-label="Decrease thickness"
                  title="One millimetre thinner"
                >
                  -1 mm
                </button>
                <input
                  id="slab-thickness"
                  type="number"
                  min={MIN_THICKNESS_MM}
                  max={MAX_THICKNESS_MM}
                  step={MM_INPUT_STEP}
                  value={thicknessText}
                  onChange={(e) => setThicknessText(e.target.value)}
                  onBlur={commitThickness}
                />
                <button
                  type="button"
                  onClick={() => stepThickness(1)}
                  disabled={thicknessMm() >= MAX_THICKNESS_MM}
                  aria-label="Increase thickness"
                  title="One millimetre thicker"
                >
                  +1 mm
                </button>
              </div>
              <div className="presets measure-presets" role="group" aria-label="Common thicknesses">
                {THICKNESS_PRESETS.map((t) => (
                  <button
                    type="button"
                    key={t}
                    className={"small" + (thicknessMm() === t ? " active" : "")}
                    aria-pressed={thicknessMm() === t}
                    onClick={() => setThicknessMm(t)}
                  >
                    {t} mm
                  </button>
                ))}
              </div>
              <small className="hint">
                Between {MIN_THICKNESS_MM} and {MAX_THICKNESS_MM} mm. The buttons move 1 mm;
                direct entry keeps fractional-millimetre precision.
              </small>
            </div>
            <div className="edge-measure-field">
              <label htmlFor="slab-overhang">Overhang (mm)</label>
              <div className="stepper">
                <button
                  type="button"
                  onClick={() => stepOverhang(-1)}
                  disabled={overhangMm() <= MIN_OVERHANG_MM}
                  aria-label="Decrease overhang"
                  title="One millimetre less overhang"
                >
                  -1 mm
                </button>
                <input
                  id="slab-overhang"
                  type="number"
                  min={MIN_OVERHANG_MM}
                  max={MAX_OVERHANG_MM}
                  step={MM_INPUT_STEP}
                  value={overhangText}
                  onChange={(e) => setOverhangText(e.target.value)}
                  onBlur={commitOverhang}
                />
                <button
                  type="button"
                  onClick={() => stepOverhang(1)}
                  disabled={overhangMm() >= MAX_OVERHANG_MM}
                  aria-label="Increase overhang"
                  title="One millimetre more overhang"
                >
                  +1 mm
                </button>
              </div>
              <div className="presets measure-presets" role="group" aria-label="Common overhangs">
                {OVERHANG_PRESETS.map((o) => (
                  <button
                    type="button"
                    key={o}
                    className={"small" + (overhangMm() === o ? " active" : "")}
                    aria-pressed={overhangMm() === o}
                    onClick={() => setOverhangMm(o)}
                  >
                    {o} mm
                  </button>
                ))}
              </div>
              <small className="hint">
                How far the slab reaches over its base, from {MIN_OVERHANG_MM} to {MAX_OVERHANG_MM} mm.
              </small>
            </div>
            <label>
              Edge
              <select value={profile} onChange={(e) => setProfile(e.target.value as EdgeProfile)}>
                {EDGE_PROFILES.map((p) => (
                  <option key={p.value} value={p.value}>{p.label}</option>
                ))}
              </select>
            </label>
            <EdgeProfilePreview thicknessMm={thicknessMm()} overhangMm={overhangMm()} profile={profile} />
          </div>
        )}
        {error && <p className="error">{error}</p>}
        {mode === "add" ? (
          <div className="shop-actions">
            <button className="primary" disabled={!canSave || busy}>
              {busy ? "Saving…" : "Add to catalog"}
            </button>
            <button className="ghost" type="button" disabled={!canSave || busy} onClick={saveToLibrary}>
              Save to my tiles
            </button>
          </div>
        ) : (
          <div className="shop-actions">
            <button className="primary" disabled={!canSave || busy}>
              {busy ? "Saving…" : mode === "edit" ? "Save changes" : mode === "product" ? "Save changes" : "Add to catalog"}
            </button>
            <button className="ghost" type="button" disabled={busy} onClick={resetForm}>
              Cancel
            </button>
          </div>
        )}
      </form>

      <div className="shop-side">
        <section className="panel">
          <div className="section-head">
            <h2>Your account</h2>
          </div>
          <ProfilePanel />
        </section>

        <section className="panel">
          <div className="section-head">
            <h2>Section</h2>
          </div>
          <div className="kind-tabs" aria-label="Filter by section">
            {FILTERS.map((f) => (
              <button key={f.key} className={filter === f.key ? "active" : ""} onClick={() => setFilter(f.key)}>
                {f.label}
              </button>
            ))}
          </div>
          <p className="hint">A tile can be in more than one section; it is listed under each of them.</p>
        </section>

        <section className="panel">
          <div className="section-head">
            <h2>History</h2>
            <button className="ghost small" onClick={toggleHistory}>
              {showHistory ? "Hide history" : "Show history"}
            </button>
          </div>
          <p className="hint">What the shop changed on its photos, newest first.</p>
          {showHistory && (
            <>
              {history.length === 0 && <p className="hint">Nothing yet.</p>}
              <ul className="history">
                {history.map((h) => (
                  <li key={h.id}>
                    {h.image_url ? (
                      <img src={h.image_url} alt="" />
                    ) : (
                      <span className="history-mark" aria-hidden="true" />
                    )}
                    <div>
                      <strong>{h.what}</strong>
                      <span className="hint">{new Date(h.at).toLocaleString()}</span>
                    </div>
                    <DeleteCross label={`Delete the history line: ${h.what}`} onClick={() => void removeHistory(h)} />
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>

        <section className="panel">
          <h2>My tiles ({filter === "all" ? tiles.length : `${shownTiles.length} of ${tiles.length}`})</h2>
          <p className="hint">Kept here for the shop: publish one to the catalog when you want the customers to see it.</p>
          {shownTiles.length === 0 && <p className="hint">No saved tiles here.</p>}
          <div className="catalog">
            {shownTiles.map((t) => {
              const edge = edgeSummary(t);
              return (
                <figure key={t.id} className="card">
                  <DeleteCross label={`Forget ${t.name}`} onClick={() => void removeTile(t)} />
                  <img src={t.image_url} alt={t.name} />
                  <figcaption>
                    <strong>{t.name}</strong>
                    <span>
                      {t.width_mm}×{t.height_mm} mm · {t.finish}
                    </span>
                    {edge && <span className="edge-note">{edge}</span>}
                    <span className="tags">{t.surfaces.map((s) => <em key={s} className="tag">{s}</em>)}</span>
                  </figcaption>
                  <div className="card-actions">
                    <button className="small" aria-label={`Add ${t.name} to the catalog`} onClick={() => startPublish(t)}>
                      Add to catalog…
                    </button>
                    <button className="ghost small" aria-label={`Edit ${t.name}`} onClick={() => startEdit(t)}>
                      Edit
                    </button>
                  </div>
                </figure>
              );
            })}
          </div>
        </section>

        <section className="panel">
          <h2>Catalog ({filter === "all" ? marbles.length : `${shownMarbles.length} of ${marbles.length}`})</h2>
          {shownMarbles.length === 0 && <p className="hint">No marbles here.</p>}
          <div className="catalog">
            {shownMarbles.map((m) => {
              const edge = edgeSummary(m);
              return (
                <figure key={m.id} className="card">
                  <DeleteCross label={`Delete ${m.name}`} onClick={() => void remove(m)} />
                  <img src={m.image_url} alt={m.name} />
                  <figcaption>
                    <strong>{m.name}</strong>
                    <span>
                      {m.width_mm}×{m.height_mm} mm · {m.finish}
                    </span>
                    {edge && <span className="edge-note">{edge}</span>}
                    <span className="tags">{m.surfaces.map((s) => <em key={s} className="tag">{s}</em>)}</span>
                    {m.source === "customer" && <span className="badge">Customer upload</span>}
                  </figcaption>
                  <div className="card-actions">
                    {m.source === "seller" && (
                      <button className="small" aria-label={`Edit ${m.name}`} onClick={() => startEditProduct(m)}>
                        Edit
                      </button>
                    )}
                    <a className="button small" href={tileLink(m.id)} aria-label={`See ${m.name} in a room`}
                       title="See this tile in a room photo">
                      See it in a room
                    </a>
                  </div>
                </figure>
              );
            })}
          </div>
        </section>
      </div>
    </div>
  );
}
