/**
 * The slab's edge profiles: what they are called, and their cross-sections.
 *
 * The shapes mirror `backend/app/pipeline/slab_edge.py` (`PROFILES`,
 * `profile_shape`), which renders them: the drawing in the seller's form and the
 * room's adjust panel must show the edge the render draws. The parity test
 * checks them against the backend's own values (`scripts/make_parity.py`).
 */
import type { EdgeProfile } from "../api";

/** The profiles, in the order they are offered. */
export const EDGE_PROFILES: { value: EdgeProfile; label: string; name: string }[] = [
  { value: "square", label: "Square (sharp and crisp)", name: "square" },
  { value: "eased", label: "Eased (corners just softened)", name: "eased" },
  { value: "bevel", label: "Bevel (45° chamfer on top)", name: "bevel" },
  { value: "half_bullnose", label: "Half bullnose (rounded top)", name: "half bullnose" },
  { value: "full_bullnose", label: "Full bullnose (rounded front)", name: "full bullnose" },
];

/** An eased edge: the corners just softened (mm). */
export const EASED_RADIUS_MM = 3;
/** A bevel's chamfer (mm), at most a third of the slab. */
export const BEVEL_MM = 10;

/** A profile's cross-section: the top corner's cut ("arc", "chamfer" or none),
 *  its size, and the bottom corner's radius (mm). */
export interface ProfileShape {
  top: "arc" | "chamfer" | null;
  size: number;
  bottom: number;
}

/** The cross-section of a profile for a slab this thick (as `slab_edge.profile_shape`). */
export function profileShape(profile: EdgeProfile, thicknessMm: number): ProfileShape {
  const t = thicknessMm;
  switch (profile) {
    case "eased": {
      const r = Math.min(EASED_RADIUS_MM, t / 2);
      return { top: "arc", size: r, bottom: r };
    }
    case "bevel":
      return { top: "chamfer", size: Math.min(BEVEL_MM, t / 3), bottom: 0 };
    case "half_bullnose":
      return { top: "arc", size: t / 2, bottom: 0 };
    case "full_bullnose":
      return { top: "arc", size: t / 2, bottom: t / 2 };
    default:
      return { top: null, size: 0, bottom: 0 };
  }
}

export function isEdgeProfile(value: unknown): value is EdgeProfile {
  return EDGE_PROFILES.some((p) => p.value === value);
}

/** The profile's name in a sentence ("half bullnose"); square for anything unknown. */
export function profileName(profile: EdgeProfile | undefined): string {
  return EDGE_PROFILES.find((p) => p.value === profile)?.name ?? "square";
}
