import type { Kind, Marble } from "../api";
import { edgeSummary } from "../components/EdgeProfilePreview";

export type { Kind } from "../api";

interface Props {
  products: Marble[];
  kind: Kind;
  onKind: (k: Kind) => void;
  onPick: (p: Marble, kind: Kind) => void;
  /** a guest's phone: the catalogue is not theirs to add to */
  guest?: boolean;
}

export const KINDS: { kind: Kind; label: string }[] = [
  { kind: "floor", label: "Floor tiles" },
  { kind: "wall", label: "Wall tiles" },
  { kind: "countertop", label: "Countertops" },
];

/** The products to pick from: the signed-in person's own, then one of them in a room.
 *
 *  There is no public catalogue: a product belongs to its seller, and it is added on the
 *  seller's own page. */
export function Catalogue({ products, kind, onKind, onPick, guest }: Props) {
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
      </div>
      {shown.length === 0 && (
        <p className="hint">
          No tiles here yet.
          {!guest && (
            <>
              {" "}
              Add one in <a href="#seller">your catalogue</a>.
            </>
          )}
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
