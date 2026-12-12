import type { ScanSurface } from "../api";

/** What a surface chip stands for: one surface, or every face of one clad object. */
export interface SurfaceTarget {
  /** a surface id, or `group:<group id>` for a clad object */
  id: string;
  label: string;
  surfaceIds: string[];
}

const GROUP = "group:";

/** "box-1" -> "Box 1". */
export function groupLabel(group: string): string {
  const m = /^([a-z]+)-(\d+)$/.exec(group);
  return m ? `${m[1][0].toUpperCase()}${m[1].slice(1)} ${m[2]}` : group;
}

/** The chips for a kind's surfaces: each plain surface on its own, the faces of one
 *  clad object (same `group`) as one chip, in the order they first appear. */
export function surfaceTargets(surfaces: ScanSurface[]): SurfaceTarget[] {
  const out: SurfaceTarget[] = [];
  const byGroup = new Map<string, SurfaceTarget>();
  for (const s of surfaces) {
    if (!s.group) {
      out.push({ id: s.id, label: s.label, surfaceIds: [s.id] });
      continue;
    }
    const known = byGroup.get(s.group);
    if (known) {
      known.surfaceIds.push(s.id);
      continue;
    }
    const t = { id: GROUP + s.group, label: groupLabel(s.group), surfaceIds: [s.id] };
    byGroup.set(s.group, t);
    out.push(t);
  }
  return out;
}

/** The surface ids a chip's target stands for: "all", a surface id or a group target;
 *  [] when it names nothing that is still there. */
export function targetIds(surfaces: ScanSurface[], target: string): string[] {
  if (target === "all") return surfaces.map((s) => s.id);
  return surfaceTargets(surfaces).find((t) => t.id === target)?.surfaceIds ?? [];
}

/** Whether a target is a clad object (several faces under one chip). */
export function isGroupTarget(target: string): boolean {
  return target.startsWith(GROUP);
}
