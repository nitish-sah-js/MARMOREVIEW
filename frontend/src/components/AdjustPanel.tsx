import { useId, useState } from "react";

import type { EdgeProfile, EdgeSettings, Layout, Look } from "../api";
import { EDGE_PROFILES } from "../lib/edgeProfiles";
import { EdgeProfilePreview } from "./EdgeProfilePreview";

export type { Look } from "../api";

interface Props {
  /** "floor tiles", "wall tiles", "countertop" – what the controls apply to */
  subject: string;
  look: Look;
  onChange: (look: Look) => void;
  /** Countertop-only room preview of the product's slab edge. */
  edge?: EdgeSettings;
  onEdgeChange?: (edge: EdgeSettings) => void;
  /** The skirting's switch: given for a wall and a floor, once a compose has said it can do something. */
  skirting?: { on: boolean; onChange: (on: boolean) => void };
}

function clamp(value: number, min: number, max: number, fallback: number): number {
  if (!Number.isFinite(value)) return fallback;
  return Math.min(max, Math.max(min, value));
}

/** The slab's thickness and overhang change in steps the room can show: a
 *  millimetre is a third of a pixel on a worktop across a kitchen. */
const EDGE_STEP_MM = 5;
const THICKNESS_PRESETS = [20, 30, 40, 60];
const OVERHANG_PRESETS = [0, 20, 30, 40];

interface MmStepperProps {
  label: string;
  noun: string;
  value: number;
  min: number;
  max: number;
  presets: number[];
  onCommit: (value: number) => void;
}

/** A millimetre value with steps, presets and a field. What is typed is a draft
 *  until it is left (or Enter is pressed), then clamped: a cleared field is not
 *  sent as 0 (the server refused it, and the room kept showing the old slab). */
function MmStepper({ label, noun, value, min, max, presets, onCommit }: MmStepperProps) {
  const [draft, setDraft] = useState<string | null>(null);
  const commit = (text: string) => {
    const v = Number(text);
    // nothing typed (the field only had the focus): nothing to send
    if (draft !== null && text.trim() !== "" && Number.isFinite(v)) onCommit(clamp(v, min, max, value));
    setDraft(null);
  };
  const id = useId();
  // Not a <label> around it all: a tap on the words or a gap went to the first button
  // inside (the -5), so the slab got thinner when the customer only touched its name.
  return (
    <div className="edge-measure-field">
      <label htmlFor={id}>{label}</label>
      <div className="stepper">
        <button type="button" aria-label={`Decrease slab ${noun}`}
          onClick={() => onCommit(clamp(value - EDGE_STEP_MM, min, max, value))}>
          -{EDGE_STEP_MM}
        </button>
        <input
          id={id}
          type="number"
          aria-label={label}
          min={min}
          max={max}
          step={0.5}
          value={draft ?? value}
          onChange={(e) => setDraft(e.target.value)}
          onBlur={(e) => commit(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") commit((e.target as HTMLInputElement).value);
          }}
        />
        <button type="button" aria-label={`Increase slab ${noun}`}
          onClick={() => onCommit(clamp(value + EDGE_STEP_MM, min, max, value))}>
          +{EDGE_STEP_MM}
        </button>
      </div>
      <div className="presets" role="group" aria-label={`${label} presets`}>
        {presets.map((p) => (
          <button key={p} type="button" aria-pressed={value === p} onClick={() => onCommit(p)}>
            {p}
          </button>
        ))}
      </div>
    </div>
  );
}

/** Laying options, tucked away: pattern, direction, joint width and colour. */
export function AdjustPanel({ subject, look, onChange, edge, onEdgeChange, skirting }: Props) {
  const set = (patch: Partial<Look>) => onChange({ ...look, ...patch });
  const setEdge = (patch: Partial<EdgeSettings>) => edge && onEdgeChange?.({ ...edge, ...patch });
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
        {skirting && (
          <div className="skirting-adjust">
            <label className="check">
              <input type="checkbox" checked={skirting.on} onChange={(e) => skirting.onChange(e.target.checked)} />
              Skirting
            </label>
            <small className="hint">
              A strip of the floor's tile along the foot of the walls. Off: the wall's tile runs down to the floor.
            </small>
          </div>
        )}
        {edge && onEdgeChange && (
          <div className="slab-edge-adjust">
            <strong>Slab edge</strong>
            <div className="row slab-edge-steppers">
              <MmStepper label="Thickness (mm)" noun="thickness" value={edge.thickness_mm} min={12} max={100}
                presets={THICKNESS_PRESETS} onCommit={(v) => setEdge({ thickness_mm: v })} />
              <MmStepper label="Overhang (mm)" noun="overhang" value={edge.overhang_mm} min={0} max={40}
                presets={OVERHANG_PRESETS} onCommit={(v) => setEdge({ overhang_mm: v })} />
            </div>
            <label>
              Corner
              <select
                value={edge.edge_profile}
                onChange={(e) => setEdge({ edge_profile: e.target.value as EdgeProfile })}
              >
                {EDGE_PROFILES.map((p) => (
                  <option key={p.value} value={p.value}>{p.label}</option>
                ))}
              </select>
            </label>
            <EdgeProfilePreview
              thicknessMm={edge.thickness_mm}
              overhangMm={edge.overhang_mm}
              profile={edge.edge_profile}
            />
            <small className="hint">
              Room preview. The catalogue product keeps its own thickness, overhang, and corner.
              An overhang of 20 mm keeps the photo's own front edge; more moves the slab out.
            </small>
          </div>
        )}
      </div>
    </details>
  );
}
