import { useEffect } from "react";

interface Props {
  /** "All walls" / "All countertops" */
  allLabel: string;
  /** one chip each: a surface, or a clad object (`surfaceGroups.ts`) */
  surfaces: { id: string; label: string }[];
  /** "all" or one chip's id */
  value: string;
  onChange: (target: string) => void;
  /** the chip under the mouse (or reached with the keyboard), null when there is none any more */
  onPoint?: (target: string | null) => void;
}

/** Choose where a tile goes: every surface of a kind, or just one of them. */
export function SurfaceChips({ allLabel, surfaces, value, onChange, onPoint }: Props) {
  useEffect(() => () => onPoint?.(null), [onPoint]); // the chips go away under the mouse: no leave is sent
  const chips = [{ id: "all", label: allLabel }, ...surfaces.map((s) => ({ id: s.id, label: s.label }))];
  return (
    <div className="chips" role="radiogroup" aria-label="Where to place it">
      {chips.map((c) => (
        <button
          key={c.id}
          role="radio"
          aria-checked={value === c.id}
          className={"chip" + (value === c.id ? " active" : "")}
          onClick={() => onChange(c.id)}
          onPointerEnter={(e) => e.pointerType === "mouse" && onPoint?.(c.id)}
          onPointerLeave={() => onPoint?.(null)}
          onFocus={(e) => e.currentTarget.matches(":focus-visible") && onPoint?.(c.id)}
          onBlur={() => onPoint?.(null)}
        >
          {c.label}
        </button>
      ))}
    </div>
  );
}
