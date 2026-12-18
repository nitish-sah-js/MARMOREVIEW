/**
 * The MarmorView logo as one horizontal lockup: the tile-stack mark, then the wordmark.
 * `marmorview-logo.svg` stacks them (a 760 x 430 box), too tall for a bar: each part is
 * the same file cropped to its own box, so the artwork is never redrawn or copied here.
 */
const SRC = "/marmorview-logo.svg";
const FILE = { x: 100, y: 140, w: 760, h: 430 }; // the file's own viewBox

/** A box of the file (its viewBox coordinates) and the scale it is shown at. */
interface Crop {
  x: number;
  y: number;
  w: number;
  h: number;
  scale: number;
}

const MARK: Crop = { x: 305, y: 162, w: 342, h: 274, scale: 0.15 };
const WORDMARK: Crop = { x: 120, y: 480, w: 712, h: 70, scale: 0.2 };

function Part({ crop }: { crop: Crop }) {
  const { x, y, w, h, scale } = crop;
  return (
    <span className="logo-part" style={{ width: w * scale, height: h * scale }}>
      <img
        src={SRC}
        alt=""
        draggable={false}
        style={{ width: FILE.w * scale, height: FILE.h * scale, left: (FILE.x - x) * scale, top: (FILE.y - y) * scale }}
      />
    </span>
  );
}

export function BrandLogo() {
  return (
    <span className="brand-logo" role="img" aria-label="MARMORVIEW">
      <Part crop={MARK} />
      <Part crop={WORDMARK} />
    </span>
  );
}
