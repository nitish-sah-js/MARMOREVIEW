import { useEffect, useMemo, useState } from "react";
import { api, type Marble, type Surface } from "../api";
import { downscaleImage } from "../image";
import { sessionId } from "../session";

const PRESETS: [number, number][] = [
  [300, 600],
  [600, 600],
  [600, 1200],
  [800, 800],
];

const MIN_MM = 50;
const MAX_MM = 5000;

interface Props {
  onAdded: (m: Marble) => void;
  onCancel: () => void;
}

/** A customer adds their own tile (photo + real size); visible only in this session. */
export function OwnTileForm({ onAdded, onCancel }: Props) {
  const [file, setFile] = useState<File | null>(null);
  // Kept as typed text so the fields can be emptied while editing.
  const [width, setWidth] = useState("600");
  const [height, setHeight] = useState("600");
  const [surface, setSurface] = useState<Surface>("floor");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const sizeOk = [width, height].every((v) => v.trim() !== "" && Number(v) >= MIN_MM && Number(v) <= MAX_MM);
  const preview = useMemo(() => (file ? URL.createObjectURL(file) : null), [file]);
  useEffect(() => () => {
    if (preview) URL.revokeObjectURL(preview);
  }, [preview]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!file || !sizeOk) return;
    setBusy(true);
    setError(null);
    try {
      const blob = await downscaleImage(file);
      const form = new FormData();
      form.append("image", blob, "tile.jpg");
      form.append("name", "My tile");
      form.append("width_mm", String(Number(width)));
      form.append("height_mm", String(Number(height)));
      form.append("finish", "polished");
      form.append("surfaces", surface);
      form.append("source", "customer");
      form.append("session_id", sessionId());
      onAdded(await api.createMarble(form));
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="panel own-tile" onSubmit={submit}>
      <h2>Try my own tile</h2>
      <p className="hint">Photograph one tile straight on, then tell us its real size.</p>
      <label className="drop">
        {preview ? <img src={preview} alt="Your tile" /> : <span>Choose tile photo</span>}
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
        />
      </label>
      <div className="presets">
        {PRESETS.map(([w, h]) => (
          <button
            type="button"
            key={`${w}x${h}`}
            className={Number(width) === w && Number(height) === h ? "active small" : "small"}
            onClick={() => {
              setWidth(String(w));
              setHeight(String(h));
            }}
          >
            {w}×{h}
          </button>
        ))}
      </div>
      <div className="row">
        <label>
          Width (mm)
          <input type="number" min={MIN_MM} max={MAX_MM} value={width} onChange={(e) => setWidth(e.target.value)} />
        </label>
        <label>
          Height (mm)
          <input type="number" min={MIN_MM} max={MAX_MM} value={height} onChange={(e) => setHeight(e.target.value)} />
        </label>
      </div>
      <div className="seg-buttons">
        {(["floor", "wall", "countertop"] as Surface[]).map((s) => (
          <button type="button" key={s} className={surface === s ? "active" : ""} onClick={() => setSurface(s)}>
            {s}
          </button>
        ))}
      </div>
      {!sizeOk && <p className="hint warn">Enter a size between {MIN_MM} and {MAX_MM} mm.</p>}
      {error && <p className="error">{error}</p>}
      <div className="row actions">
        <button type="button" className="ghost" onClick={onCancel}>
          Cancel
        </button>
        <button className="primary" disabled={!file || !sizeOk || busy}>
          {busy ? "Adding…" : "Add my tile"}
        </button>
      </div>
    </form>
  );
}
