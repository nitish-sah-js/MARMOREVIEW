import { useCallback, useEffect, useMemo, useState } from "react";
import { api, ApiError, setShopKey, type Finish, type Marble, type Surface } from "../api";

const SURFACES: Surface[] = ["floor", "wall", "countertop"];

interface Props {
  /** The catalogue changed (the customer side reloads its products). */
  onChange: () => void;
}

/** Shopkeeper side (at #shop): add marble slabs to the catalog with their real size. */
export function ShopUpload({ onChange }: Props) {
  const [marbles, setMarbles] = useState<Marble[]>([]);
  // The server wants the shop key: null = not asked, else the key form (with a message).
  const [keyPrompt, setKeyPrompt] = useState<string | null>(null);
  const [keyInput, setKeyInput] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [name, setName] = useState("");
  const [width, setWidth] = useState(1200);
  const [height, setHeight] = useState(600);
  const [finish, setFinish] = useState<Finish>("polished");
  const [surfaces, setSurfaces] = useState<Surface[]>(["floor", "wall"]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const preview = useMemo(() => (file ? URL.createObjectURL(file) : null), [file]);
  useEffect(() => () => {
    if (preview) URL.revokeObjectURL(preview);
  }, [preview]);

  /** Runs a shop request; a 403 asks for the shop key instead of failing. */
  const guarded = useCallback(async <T,>(run: () => Promise<T>): Promise<T | undefined> => {
    try {
      const out = await run();
      setKeyPrompt(null);
      return out;
    } catch (e) {
      if (e instanceof ApiError && e.status === 403) {
        setKeyPrompt((p) => (p === null ? "" : "That key was not accepted."));
        return undefined;
      }
      throw e;
    }
  }, []);

  const load = useCallback(async () => {
    try {
      const all = await guarded(api.listAllMarbles);
      if (all) setMarbles(all);
    } catch (e) {
      setError(`Cannot load the catalog: ${(e as Error).message}`);
    }
  }, [guarded]);
  useEffect(() => {
    load();
  }, [load]);

  function saveKey(e: React.FormEvent) {
    e.preventDefault();
    setShopKey(keyInput.trim());
    setKeyInput("");
    load();
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!file || surfaces.length === 0) return;
    setBusy(true);
    setError(null);
    const form = new FormData();
    form.append("image", file);
    form.append("name", name || file.name.replace(/\.[^.]+$/, ""));
    form.append("width_mm", String(width));
    form.append("height_mm", String(height));
    form.append("finish", finish);
    form.append("surfaces", surfaces.join(","));
    form.append("source", "shop");
    try {
      if (await guarded(() => api.createShopMarble(form))) {
        setFile(null);
        setName("");
        load();
        onChange();
      }
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function remove(m: Marble) {
    if (!window.confirm(`Delete "${m.name}" from the catalog?`)) return;
    try {
      if (await guarded(() => api.deleteMarble(m.id))) {
        load();
        onChange();
      }
    } catch (err) {
      setError((err as Error).message);
    }
  }

  if (keyPrompt !== null) {
    return (
      <form className="panel shop-key" onSubmit={saveKey}>
        <h2>Shop key</h2>
        <p className="hint">This page is for the shop. Enter the shop key to manage the catalog.</p>
        <label>
          Key
          <input type="password" autoComplete="current-password" value={keyInput} onChange={(e) => setKeyInput(e.target.value)} autoFocus />
        </label>
        {keyPrompt && <p className="error">{keyPrompt}</p>}
        <button className="primary" disabled={!keyInput.trim()}>
          Continue
        </button>
      </form>
    );
  }

  return (
    <div className="shop">
      <form className="panel shop-form" onSubmit={submit}>
        <h2>Add a marble</h2>
        <p className="hint">Upload a straight, evenly lit photo of one slab or tile. The size sets how big the pattern appears in rooms.</p>
        <label className="drop">
          {preview ? <img src={preview} alt="Selected marble" /> : <span>Choose slab photo</span>}
          <input type="file" accept="image/*" onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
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
        <fieldset className="surfaces">
          <legend>Suitable for</legend>
          {SURFACES.map((k) => (
            <label key={k} className="check">
              <input
                type="checkbox"
                checked={surfaces.includes(k)}
                onChange={(e) => setSurfaces(e.target.checked ? [...surfaces, k] : surfaces.filter((x) => x !== k))}
              />
              {k}
            </label>
          ))}
        </fieldset>
        {error && <p className="error">{error}</p>}
        <button className="primary" disabled={!file || busy || surfaces.length === 0}>
          {busy ? "Uploading…" : "Add to catalog"}
        </button>
      </form>

      <section className="panel">
        <h2>Catalog ({marbles.length})</h2>
        {marbles.length === 0 && <p className="hint">No marbles yet.</p>}
        <div className="catalog">
          {marbles.map((m) => (
            <figure key={m.id} className="card">
              <img src={m.image_url} alt={m.name} />
              <figcaption>
                <strong>{m.name}</strong>
                <span>
                  {m.width_mm}×{m.height_mm} mm · {m.finish}
                </span>
                {m.source === "customer" && <span className="badge">Customer upload</span>}
              </figcaption>
              <button className="ghost small" onClick={() => remove(m)}>
                Delete
              </button>
            </figure>
          ))}
        </div>
      </section>
    </div>
  );
}
