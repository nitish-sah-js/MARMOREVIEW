import type { Kind, Marble } from "../api";
import { edgeSummary } from "../components/EdgeProfilePreview";

export type { Kind } from "../api";

interface Props {
  products: Marble[];
  kind: Kind;
  onKind: (k: Kind) => void;
  onPick: (p: Marble, kind: Kind) => void;
  onOwnTile: () => void;
}

export const KINDS: { kind: Kind; label: string }[] = [
  { kind: "floor", label: "Floor tiles" },
  { kind: "wall", label: "Wall tiles" },
  { kind: "countertop", label: "Countertops" },
];

/** The customer's page: the tiles they uploaded, then see them in their own room.
 *
 *  There is no public catalogue any more: a product belongs to its seller, so
 *  the customer works with their own tiles. */
export function Catalogue({ products, kind, onKind, onPick, onOwnTile }: Props) {
  const shown = products.filter((p) => p.surfaces.includes(kind));

  return (
    <div className="catalogue">
      <div className="cat-head">
        <nav className="kind-tabs" aria-label="Product type">
          {KINDS.map((k) => (
            <button key={k.kind} className={kind === k.kind ? "active" : ""} onClick={() => onKind(k.kind)}>
              {k.label}
            </button>
          ))}
        </nav>
        <button className="ghost" onClick={onOwnTile}>
          Try my own tile
        </button>
      </div>
      {shown.length === 0 && (
        <p className="hint">
          No tiles here yet. Add one of your own and see it in your room.
        </p>
      )}
      <div className="product-grid">
        {shown.map((p) => {
          const edge = edgeSummary(p);
          return (
            <figure key={p.id} className="card product">
              <img src={p.image_url} alt={p.name} />
              <figcaption>
                <strong>{p.name}</strong>
                <span>
                  {p.width_mm}×{p.height_mm} mm · {p.finish}
                </span>
                {edge && <span className="edge-note">{edge}</span>}
                {p.source === "customer" && <span className="badge">Your tile</span>}
              </figcaption>
              <button className="primary small" onClick={() => onPick(p, kind)}>
                See it in my room
              </button>
            </figure>
          );
        })}
      </div>
    </div>
  );
}
