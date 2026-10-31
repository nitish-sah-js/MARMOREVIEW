import type { Marble } from "../api";

export type Kind = "floor" | "wall" | "countertop";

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

/** Customer entry point: pick a product first, then see it in your own room. */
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
      {shown.length === 0 && <p className="hint">No products in this category yet.</p>}
      <div className="product-grid">
        {shown.map((p) => (
          <figure key={p.id} className="card product">
            <img src={p.image_url} alt={p.name} />
            <figcaption>
              <strong>{p.name}</strong>
              <span>
                {p.width_mm}×{p.height_mm} mm · {p.finish}
              </span>
              {p.source === "customer" && <span className="badge">Your tile</span>}
            </figcaption>
            <button className="primary small" onClick={() => onPick(p, kind)}>
              See it in my room
            </button>
          </figure>
        ))}
      </div>
    </div>
  );
}
