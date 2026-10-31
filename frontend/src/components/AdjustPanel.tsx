import type { Layout } from "../api";

export interface Look {
  layout: Layout;
  grout_mm: number;
  grout_color: string;
  rotation_deg: number;
}

interface Props {
  /** "floor tiles", "wall tiles", "countertop" – what the controls apply to */
  subject: string;
  look: Look;
  onChange: (look: Look) => void;
}

/** Laying options, tucked away: pattern, direction, joint width and colour. */
export function AdjustPanel({ subject, look, onChange }: Props) {
  const set = (patch: Partial<Look>) => onChange({ ...look, ...patch });
  return (
    <details className="adjust">
      <summary>Adjust {subject}</summary>
      <div className="adjust-body">
        <label>
          Pattern
          <select value={look.layout} onChange={(e) => set({ layout: e.target.value as Layout })}>
            <option value="straight">Straight grid</option>
            <option value="staggered">Staggered (brick)</option>
            <option value="continuous">Continuous slab (no joints)</option>
          </select>
        </label>
        <label>
          Direction
          <select value={look.rotation_deg} onChange={(e) => set({ rotation_deg: Number(e.target.value) })}>
            <option value={0}>Straight</option>
            <option value={90}>Rotated 90°</option>
            <option value={45}>Diagonal 45°</option>
          </select>
        </label>
        {look.layout !== "continuous" && (
          <div className="row">
            <label>
              Joint (mm)
              <input
                type="number"
                min={0}
                max={20}
                step={0.5}
                value={look.grout_mm}
                onChange={(e) => {
                  const v = Number(e.target.value);
                  if (e.target.value !== "" && v >= 0 && v <= 20) set({ grout_mm: v });
                }}
              />
            </label>
            <label>
              Joint colour
              <input type="color" value={look.grout_color} onChange={(e) => set({ grout_color: e.target.value })} />
            </label>
          </div>
        )}
      </div>
    </details>
  );
}
