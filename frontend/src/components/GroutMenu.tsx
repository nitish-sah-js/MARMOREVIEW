import { useEffect, useId, useRef } from "react";

import type { Look } from "../api";
import { GROUT_COLORS, GROUT_MAX_MM, GROUT_MIN_MM, GROUT_STEP_MM, sameColor } from "../lib/grout";
import { CloseIcon } from "./icons";

interface Props {
  look: Look;
  /** the settings the surfaces do not share (`look` is the first one's) */
  differs?: (keyof Look)[];
  /** the setting that was touched, also when it is what `look` has already */
  onChange: (change: Partial<Look>) => void;
  onClose: () => void;
}

/** The joints between the tiles: how wide (the gap) and what colour. A dialog over the room,
 *  closed by its cross, Esc or a tap outside it; every change is laid at once. */
export function GroutMenu({ look, differs = [], onChange, onClose }: Props) {
  const title = useId();
  const closeRef = useRef<HTMLButtonElement>(null);
  const none = look.layout === "continuous" && !differs.includes("layout"); // a continuous slab has no joints to set

  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="dialog-backdrop" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className="dialog grout-dialog" role="dialog" aria-modal="true" aria-labelledby={title}>
        <header className="dialog-head">
          <h2 id={title}>Grout Setting</h2>
          <button ref={closeRef} type="button" className="dialog-close" aria-label="Close" onClick={onClose}>
            <CloseIcon />
          </button>
        </header>
        <div className="dialog-body">
          {none && <p className="hint">A continuous slab has no joints. Choose another pattern in the menu to set them.</p>}
          <div className="grout-gap">
            <label htmlFor={`${title}-gap`}>Gap</label>
            <output htmlFor={`${title}-gap`}>{differs.includes("grout_mm") ? "Varies" : `${look.grout_mm} mm`}</output>
            <input
              id={`${title}-gap`}
              type="range"
              min={GROUT_MIN_MM}
              max={GROUT_MAX_MM}
              step={GROUT_STEP_MM}
              value={look.grout_mm}
              disabled={none}
              onChange={(e) => onChange({ grout_mm: Number(e.target.value) })}
            />
          </div>
          <div className="grout-swatches" role="group" aria-label="Grout colour">
            {GROUT_COLORS.map((c) => (
              <button
                key={c.hex}
                type="button"
                className="swatch"
                style={{ background: c.hex }}
                title={c.name}
                aria-label={`${c.name} ${c.hex}`}
                aria-pressed={!differs.includes("grout_color") && sameColor(look.grout_color, c.hex)}
                disabled={none}
                onClick={() => onChange({ grout_color: c.hex })}
              />
            ))}
          </div>
          <label className="grout-custom">
            Another colour
            <input type="color" value={look.grout_color} disabled={none} onChange={(e) => onChange({ grout_color: e.target.value })} />
          </label>
        </div>
      </div>
    </div>
  );
}
