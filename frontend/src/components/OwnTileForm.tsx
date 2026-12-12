import { useEffect, useMemo, useState } from "react";
import type { Marble, Kind } from "../api";
import { defaultTileName, useOwnTile } from "../hooks/useOwnTile";
import { ErrorNote } from "./ErrorNote";
import { PhotoInput } from "./PhotoInput";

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
  const [surface, setSurface] = useState<Kind>("floor");
  const [name, setName] = useState("");
  const { busy, error, add } = useOwnTile();
  const sizeOk = [width, height].every((v) => v.trim() !== "" && Number(v) >= MIN_MM && Number(v) <= MAX_MM);
  const preview = useMemo(() => (file ? URL.createObjectURL(file) : null), [file]);
  useEffect(() => () => {
    if (preview) URL.revokeObjectURL(preview);
  }, [preview]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!file || !sizeOk) return;
    const tile = await add(file, Number(width), Number(height), surface, name);
    if (tile) onAdded(tile);
  }

  return (
    <form className="panel own-tile" onSubmit={submit}>
      <h2>Try my own tile</h2>
      <p className="hint">Photograph one tile straight on, then tell us its real size.</p>
      <label className="drop">
        {preview ? <img src={preview} alt="Your tile" /> : <span>Choose tile photo</span>}
        <PhotoInput onFile={(chosen) => setFile(chosen ?? null)} />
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
        {(["floor", "wall", "countertop"] as Kind[]).map((s) => (
          <button type="button" key={s} className={surface === s ? "active" : ""} onClick={() => setSurface(s)}>
            {s}
          </button>
        ))}
      </div>
      <label>
        Name (optional)
        <input
          value={name}
          maxLength={80}
          autoComplete="off"
          placeholder={sizeOk ? defaultTileName(surface, Number(width), Number(height)) : "My tile"}
          onChange={(e) => setName(e.target.value)}
        />
      </label>
      {!sizeOk && <p className="hint warn">Enter a size between {MIN_MM} and {MAX_MM} mm.</p>}
      <ErrorNote message={error} />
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
