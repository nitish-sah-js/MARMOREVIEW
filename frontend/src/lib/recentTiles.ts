/** How many recently used tiles are kept. */
export const RECENT_MAX = 6;

/** The recently used ids with `id` put first (once), the oldest dropped past the limit. */
export function pushRecent(ids: string[], id: string, max = RECENT_MAX): string[] {
  return [id, ...ids.filter((x) => x !== id)].slice(0, max);
}

export const isStringArray = (v: unknown): v is string[] => Array.isArray(v) && v.every((x) => typeof x === "string");
export const isTileView = (v: unknown): v is "grid" | "list" => v === "grid" || v === "list";
