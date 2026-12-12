import type { Kind } from "../api";
import { useAuth } from "../auth";
import { useShare } from "../hooks/useShare";
import type { StoredLayer } from "../lib/restore";

/**
 * "Send to customer": a signed-in seller (or the admin) shares the room on screen with
 * the tiles laid on it. The link opens that room with those tiles for anybody, signed in
 * or not, and nothing else of the seller's (`backend/app/api/share.py`). Nothing is shown
 * to a visitor: only the products' owner may share them.
 */
export function ShareButton({ roomId, kind, layers, skirting }: {
  roomId: string;
  kind: Kind;
  /** the room view's layers as its link keeps them (`storedLayers` of `lib/restore.ts`) */
  layers: StoredLayer[];
  skirting: boolean;
}) {
  const { user } = useAuth();
  const { link, outcome, busy, error, share } = useShare(roomId, kind, layers, skirting);
  if (!user) return null;

  return (
    <div className="share" role="group" aria-label="Share with a customer">
      <button className="small" type="button" disabled={busy || layers.length === 0} onClick={() => void share()}>
        {busy ? "Making the link…" : "Send to customer"}
      </button>
      {outcome === "copied" && (
        <span className="hint" role="status">
          Link copied
        </span>
      )}
      {outcome === "shared" && (
        <span className="hint" role="status">
          Link shared
        </span>
      )}
      {link && (
        <label className="hint">
          {outcome === "shown" ? "Copy this link: " : "The link: "}
          <input type="text" readOnly value={link} aria-label="Share link" onFocus={(e) => e.currentTarget.select()} />
        </label>
      )}
      {error && <p className="error">{error}</p>}
    </div>
  );
}
