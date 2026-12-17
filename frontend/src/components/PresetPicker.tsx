import { useState } from "react";

import type { Room } from "../api";
import { usePresets } from "../hooks/usePresets";

interface Props {
  /** The room the picked preset was copied into: shown as a fresh upload would be. */
  onOpen: (room: Room) => void;
  disabled?: boolean;
  /** Behind a button (in a room that is already open) instead of laid out at once. */
  collapsed?: boolean;
  /** The list is read again when this changes. */
  watch?: unknown;
}

/** The saved rooms to start from: the seller's own presets and the ones the admin shares
 *  with every seller. Nothing is shown when there are none. */
export function PresetPicker({ onOpen, disabled, collapsed, watch }: Props) {
  const { presets, busy, error, open } = usePresets(watch, onOpen);
  const [shown, setShown] = useState(false);

  if (presets.length === 0) return null;
  const list = (
    <div className="preset-list">
      {presets.map((p) => (
        <button key={p.id} className="tray-item" disabled={busy || disabled} onClick={() => void open(p)}>
          <img src={p.image_url} alt="" loading="lazy" decoding="async" />
          <span className="tray-name">{p.name}</span>
          <span className="tray-size">{p.shared ? "Shared by the admin" : "Your preset"}</span>
        </button>
      ))}
    </div>
  );

  return (
    <div className="presets" role="group" aria-label="Saved rooms">
      {collapsed ? (
        <button className="ghost small" aria-expanded={shown} onClick={() => setShown((s) => !s)}>
          Start from a saved room
        </button>
      ) : (
        <span className="eyebrow">Or start from a saved room</span>
      )}
      {(!collapsed || shown) && list}
      {busy && (
        <span className="hint" role="status">
          Opening the room…
        </span>
      )}
      {error && <span className="error">{error}</span>}
    </div>
  );
}
