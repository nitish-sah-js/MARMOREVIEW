interface Props {
  /** "All walls" / "All countertops" */
  allLabel: string;
  /** one chip each: a surface, or a clad object (`surfaceGroups.ts`) */
  surfaces: { id: string; label: string }[];
  /** "all" or one chip's id */
  value: string;
  onChange: (target: string) => void;
}

/** Choose where a tile goes: every surface of a kind, or just one of them. */
export function SurfaceChips({ allLabel, surfaces, value, onChange }: Props) {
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
        >
          {c.label}
        </button>
      ))}
    </div>
  );
}
