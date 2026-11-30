import type { EdgeProfile, Surface } from "../api";
import { profileName, profileShape } from "../lib/edgeProfiles";

interface Props {
  /** The slab's nominal thickness (mm). */
  thicknessMm: number;
  /** How far the slab reaches over its base (mm). */
  overhangMm: number;
  /** How the slab's front corners are finished. */
  profile: EdgeProfile;
}

/** The drawing's frame: the slab changes size inside it, the frame does not. */
const W = 340;
const H = 200;
/** The slab's front (the profile's side) and its back, in the drawing. */
const FRONT = 110;
const BACK = 300;
const TOP = 46;
/** Millimetres to drawing units: the thickness, the overhang and the profile's
 *  curves are all drawn at this one scale, so their proportions are the slab's. */
const SCALE = 1.1;
/** How much of the base is drawn under the slab. */
const BASE_H = 34;

/** The slab's cross-section: the top, the profile at the front, the underside. */
function sectionPath(profile: EdgeProfile, thicknessMm: number): string {
  const t = Math.max(0, thicknessMm) * SCALE;
  const shape = profileShape(profile, Math.max(0, thicknessMm));
  const c = shape.size * SCALE;
  const rb = shape.bottom * SCALE;
  const bottom = TOP + t;
  const parts = [`M ${BACK} ${TOP}`];
  if (shape.top === "arc" && c > 0) {
    parts.push(`L ${FRONT + c} ${TOP}`, `A ${c} ${c} 0 0 0 ${FRONT} ${TOP + c}`);
  } else if (shape.top === "chamfer" && c > 0) {
    parts.push(`L ${FRONT + c} ${TOP}`, `L ${FRONT} ${TOP + c}`);
  } else {
    parts.push(`L ${FRONT} ${TOP}`);
  }
  if (rb > 0) {
    parts.push(`L ${FRONT} ${bottom - rb}`, `A ${rb} ${rb} 0 0 0 ${FRONT + rb} ${bottom}`);
  } else {
    parts.push(`L ${FRONT} ${bottom}`);
  }
  parts.push(`L ${BACK} ${bottom}`, "Z");
  return parts.join(" ");
}

/** A cross-section of the slab's edge, seen from the side: its thickness, its
 *  front profile and how far it reaches over the base, drawn to one scale (the
 *  room around it is not). The profile is the one the render draws. */
export function EdgeProfilePreview({ thicknessMm, overhangMm, profile }: Props) {
  const t = Math.max(0, thicknessMm) * SCALE;
  const ov = Math.max(0, overhangMm) * SCALE;
  const bottom = TOP + t;
  const baseFront = FRONT + ov;
  const floor = bottom + BASE_H;
  const name = profileName(profile);
  const description = `Schematic of the slab's edge: ${thicknessMm} mm thick, ${overhangMm} mm overhang, ${name} corner.`;

  return (
    <figure className="edge-preview">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={description}>
        {/* the base the slab rests on, set back by the overhang */}
        <rect x={baseFront} y={bottom} width={BACK - baseFront} height={BASE_H}
          fill="var(--base-face)" stroke="var(--base-line)" />
        <line x1={FRONT - 40} y1={floor} x2={W - 10} y2={floor} stroke="var(--base-line)" strokeWidth="1" />
        {/* the shadow under the slab's overhang */}
        <rect x={baseFront} y={bottom} width={BACK - baseFront} height={5} fill="var(--slab-shadow)" />
        {/* the slab, cut through: its profile is at the front */}
        <path d={sectionPath(profile, thicknessMm)} fill="var(--slab-front)" stroke="var(--slab-line)" strokeWidth="1" />
        <line x1={FRONT - 30} y1={TOP} x2={FRONT - 4} y2={TOP} stroke="var(--muted)" strokeDasharray="2 2" />
        {/* the thickness, measured behind the slab */}
        <g stroke="var(--muted)" strokeWidth="1" fill="none">
          <path d={`M ${BACK + 12} ${TOP} L ${BACK + 12} ${bottom}`} />
          <path d={`M ${BACK + 8} ${TOP} L ${BACK + 16} ${TOP}`} />
          <path d={`M ${BACK + 8} ${bottom} L ${BACK + 16} ${bottom}`} />
        </g>
        <text x={BACK + 4} y={TOP - 6} fontSize="9" fill="var(--muted)">
          {thicknessMm} mm
        </text>
        {/* the overhang, measured under the slab's front */}
        <g stroke="var(--muted)" strokeWidth="1" fill="none">
          <path d={`M ${FRONT} ${floor + 10} L ${baseFront} ${floor + 10}`} />
          <path d={`M ${FRONT} ${floor + 6} L ${FRONT} ${floor + 14}`} />
          <path d={`M ${baseFront} ${floor + 6} L ${baseFront} ${floor + 14}`} />
        </g>
        <text x={FRONT - 6} y={floor + 13} fontSize="9" textAnchor="end" fill="var(--muted)">
          {overhangMm} mm overhang
        </text>
        <text x={FRONT - 34} y={TOP - 6} fontSize="9" fill="var(--muted)">
          front
        </text>
      </svg>
      <figcaption>
        Cross-section: {thicknessMm} mm thick, {overhangMm} mm overhang, {name} corner. The room
        is not to scale; the edge is.
      </figcaption>
    </figure>
  );
}

/** What a card says about a countertop's slab (nothing for the other surfaces). */
export function edgeSummary(t: {
  surfaces: Surface[];
  thickness_mm: number;
  overhang_mm: number;
  edge_profile: EdgeProfile;
}): string | null {
  if (!t.surfaces.includes("countertop") || !Number.isFinite(t.thickness_mm)) return null;
  return `${t.thickness_mm} mm · ${t.overhang_mm} mm overhang · ${profileName(t.edge_profile)}`;
}
