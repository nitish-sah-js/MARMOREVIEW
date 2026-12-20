import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent, type ReactNode } from "react";

import { highlightPixels, pieceAt, type SurfaceMap } from "../lib/surfaceMap";

interface Props {
  /** null while there is nothing to hover (no scan, the masks on their way, a phone) */
  map: SurfaceMap | null;
  /** lit from outside the photo (a button is hovered): wins over what the mouse is on */
  pointed: string[] | null;
  /** the picture; this frame takes its size */
  children: ReactNode;
}

/** The room's picture, with the surface under the mouse lit up and named. It only looks: every
 *  press goes to the picture, and a finger lights nothing. */
export function SurfaceHover({ map, pointed, children }: Props) {
  const [under, setUnder] = useState<string | null>(null);
  const canvas = useRef<HTMLCanvasElement>(null);

  const onMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    // a pressed button is dragging the divider
    if (!map || e.pointerType !== "mouse" || e.buttons) return setUnder(null);
    const r = e.currentTarget.getBoundingClientRect();
    setUnder(pieceAt(map, (e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height));
  };

  const wanted = pointed ?? (under ? [under] : []);
  const names = map
    ? map.pieces.flatMap((p, k) => (wanted.includes(p.id) && map.spots[k] ? [{ id: p.id, label: p.label, spot: map.spots[k]! }] : []))
    : [];
  const lit = names.map((n) => n.id).join(" ");

  useEffect(() => {
    if (!map || !lit) return;
    const ctx = canvas.current?.getContext("2d");
    ctx?.putImageData(new ImageData(highlightPixels(map, lit.split(" ")) as ImageData["data"], map.width, map.height), 0, 0);
  }, [map, lit]);

  return (
    <div className={"surface-hover" + (map ? " ready" : "")} onPointerMove={onMove} onPointerDown={() => setUnder(null)}
      onPointerLeave={() => setUnder(null)}>
      {children}
      {map && lit && (
        <div className="surface-light" aria-hidden="true">
          <canvas ref={canvas} width={map.width} height={map.height} />
          {names.map((n) => (
            <span key={n.id} className="surface-name"
              style={{ left: `clamp(56px, ${n.spot[0] * 100}%, calc(100% - 56px))`, top: `clamp(18px, ${n.spot[1] * 100}%, calc(100% - 18px))` }}>
              {n.label}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}
