/**
 * The model check (the admin's): over the room photo, what the label model called a kind (light orange)
 * and what our scan tiles as that kind (light blue); stripes of both where they agree. The server's
 * `services/label_check.py` makes the maps and the numbers; this is the picture and the point under the mouse.
 */
import type { LabelCheck } from "../api";

export const KINDS = ["floor", "wall", "countertop"] as const;
export type CheckKind = (typeof KINDS)[number];

/** The model's code of each kind (`labels.py`: FLOOR 1, WALL 2, COUNTERTOP 4). */
export const MODEL_CODE: Record<CheckKind, number> = { floor: 1, wall: 2, countertop: 4 };
/** Our map's value of each kind (`label_check.py`'s `ours_png`). */
export const OURS_VALUE: Record<CheckKind, number> = { floor: 1, wall: 2, countertop: 3 };

/** The three grey pictures, read at their own size. */
export interface CheckMaps {
  width: number;
  height: number;
  codes: Uint8Array;
  ours: Uint8Array;
  classes: Uint8Array | null;
}

// light orange, light blue: both see-through, so the photo stays readable under them
export const MODEL_RGBA = [255, 160, 70, 120] as const;
export const OURS_RGBA = [70, 160, 255, 120] as const;
/** The stripes where both agree: this many pixels of the map each. */
const STRIPE = 3;

function pixelAt(maps: CheckMaps, fx: number, fy: number): number | null {
  if (!(fx >= 0 && fx < 1 && fy >= 0 && fy < 1)) return null;
  return Math.floor(fy * maps.height) * maps.width + Math.floor(fx * maps.width);
}

/** The kind at a point (fractions of the picture): ours there, else the model's; null for neither. */
export function kindAt(maps: CheckMaps, fx: number, fy: number): CheckKind | null {
  const i = pixelAt(maps, fx, fy);
  if (i === null) return null;
  return KINDS.find((k) => maps.ours[i] === OURS_VALUE[k]) ?? KINDS.find((k) => maps.codes[i] === MODEL_CODE[k]) ?? null;
}

/** What the model said at a point: its class name (when kept) and the code it folds to; ours there. */
export function saidAt(maps: CheckMaps, check: LabelCheck, fx: number, fy: number) {
  const i = pixelAt(maps, fx, fy);
  if (i === null) return null;
  const code = check.code_names[String(maps.codes[i])] ?? "other";
  const cls = maps.classes && check.class_names ? (check.class_names[maps.classes[i]] ?? null) : null;
  const ours = KINDS.find((k) => maps.ours[i] === OURS_VALUE[k]) ?? null;
  return { className: cls ? cls.split(",")[0].trim() : null, code, ours };
}

/** The overlay of one kind as a picture (RGBA) of the maps' size: orange where only the model has it,
 *  blue where only we do, diagonal stripes of both where both do; clear elsewhere. */
export function overlayPixels(maps: CheckMaps, kind: CheckKind): Uint8ClampedArray {
  const px = new Uint8ClampedArray(maps.width * maps.height * 4);
  const [code, value] = [MODEL_CODE[kind], OURS_VALUE[kind]];
  for (let i = 0; i < maps.codes.length; i++) {
    const model = maps.codes[i] === code;
    const ours = maps.ours[i] === value;
    if (!model && !ours) continue;
    let rgba: readonly number[] = model ? MODEL_RGBA : OURS_RGBA;
    if (model && ours) {
      const [x, y] = [i % maps.width, Math.floor(i / maps.width)];
      rgba = Math.floor((x + y) / STRIPE) % 2 ? MODEL_RGBA : OURS_RGBA;
    }
    px.set(rgba, i * 4);
  }
  return px;
}

/** A share of the photo, "12.3 %". */
export function pct(v: number): string {
  return `${v.toFixed(1)} %`;
}

/** A ratio as a percentage, "—" when there is nothing to divide by. */
export function ratio(v: number | null): string {
  return v === null ? "—" : `${Math.round(v * 100)} %`;
}
