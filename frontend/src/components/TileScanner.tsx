import { type KeyboardEvent, type PointerEvent, useRef } from "react";

import { useCamera } from "../hooks/useCamera";
import { useLiveOutline } from "../hooks/useLiveOutline";
import type { TileScan } from "../hooks/useTileScan";
import { type Corners, cornersValid } from "../lib/tileOutline";
import { ErrorNote } from "./ErrorNote";
import { PhotoInput } from "./PhotoInput";

const CORNER_NAMES = ["Top left corner", "Top right corner", "Bottom right corner", "Bottom left corner"];
const KEY_STEP = 0.005;

const clamp01 = (v: number) => Math.round(Math.min(1, Math.max(0, v)) * 1000) / 1000;

function polygon(c: Corners): string {
  return c.map(([x, y]) => `${x},${y}`).join(" ");
}

/** The camera, live, with the tile's outline over it. Mounted only while this step shows,
 *  so the camera is asked for then and released when the step ends. */
function CameraStep({ scan }: { scan: TileScan }) {
  const { videoRef, state, capture } = useCamera(true);
  const { outline, steady } = useLiveOutline(videoRef, state === "live");
  // without the live camera the phone's own camera app still takes the photo (a file input with
  // `capture` opens it, no permission or https needed)
  const noLive = state === "denied" || state === "unavailable";
  const sentence =
    state === "starting"
      ? "Opening the camera…"
      : state === "denied"
        ? "The camera was not allowed on this page. Tap Take a photo to use your phone's camera, or allow the camera in the browser's settings."
        : state === "unavailable"
          ? "The camera cannot open here. Tap Take a photo to use your phone's camera, or choose a photo you already have."
          : steady
            ? "Hold still, then take the photo."
            : "Put the whole tile in the picture, on a plain surface.";
  return (
    <>
      {!noLive && (
        <div className="scanner-frame">
          <video ref={videoRef} playsInline muted />
          {outline && (
            <svg viewBox="0 0 1 1" preserveAspectRatio="none" aria-hidden="true">
              <polygon points={polygon(outline)} className={steady ? "steady" : ""} />
            </svg>
          )}
        </div>
      )}
      <p className="hint">{sentence}</p>
      <ErrorNote message={scan.error} />
      <div className="scanner-actions">
        {noLive ? (
          <label className="button primary">
            Take a photo
            <PhotoInput capture="environment" onFile={(f) => f && void scan.choose(f)} />
          </label>
        ) : (
          <button
            type="button"
            className="primary"
            disabled={state !== "live"}
            onClick={() => {
              void scan.shoot(capture);
            }}
          >
            Take photo
          </button>
        )}
        <label className="button ghost">
          Choose a photo
          <PhotoInput onFile={(f) => f && void scan.choose(f)} />
        </label>
        <button type="button" className="ghost" onClick={scan.close}>
          Cancel
        </button>
      </div>
    </>
  );
}

/** The photo with the tile's four corners, which the seller drags onto the tile's own. */
function CornerStep({ scan }: { scan: TileScan }) {
  const stage = useRef<HTMLDivElement>(null);
  const dragging = useRef<number | null>(null);
  const saving = scan.step === "saving";

  function moved(k: number, x: number, y: number): Corners {
    return scan.corners.map((c, i) => (i === k ? [clamp01(x), clamp01(y)] : c)) as Corners;
  }

  function onMove(e: PointerEvent<HTMLDivElement>) {
    if (dragging.current === null || !stage.current) return;
    const box = stage.current.getBoundingClientRect();
    scan.setCorners(moved(dragging.current, (e.clientX - box.left) / box.width, (e.clientY - box.top) / box.height));
  }

  function onKey(k: number, e: KeyboardEvent<HTMLButtonElement>) {
    const [x, y] = scan.corners[k];
    const step: Record<string, [number, number]> = {
      ArrowLeft: [-KEY_STEP, 0],
      ArrowRight: [KEY_STEP, 0],
      ArrowUp: [0, -KEY_STEP],
      ArrowDown: [0, KEY_STEP],
    };
    const d = step[e.key];
    if (!d) return;
    e.preventDefault();
    scan.setCorners(moved(k, x + d[0], y + d[1]));
  }

  return (
    <>
      <div
        className="scanner-stage"
        data-testid="scanner-stage"
        ref={stage}
        onPointerMove={onMove}
        onPointerUp={() => (dragging.current = null)}
        onPointerCancel={() => (dragging.current = null)}
      >
        {scan.photoUrl && <img src={scan.photoUrl} alt="The photo of the tile" draggable={false} />}
        <svg viewBox="0 0 1 1" preserveAspectRatio="none" aria-hidden="true">
          <polygon points={polygon(scan.corners)} />
        </svg>
        {scan.corners.map(([x, y], k) => (
          <button
            key={CORNER_NAMES[k]}
            type="button"
            className="corner"
            aria-label={CORNER_NAMES[k]}
            style={{ left: `${x * 100}%`, top: `${y * 100}%` }}
            onPointerDown={(e) => {
              dragging.current = k;
              stage.current?.setPointerCapture?.(e.pointerId);
            }}
            onKeyDown={(e) => onKey(k, e)}
          />
        ))}
      </div>
      <p className="hint">
        {scan.found
          ? "This is the tile we found. Drag a corner if it is off."
          : "We could not find the tile's edges. Drag the corners onto them."}
      </p>
      {scan.sharp === false && (
        <p className="hint warn">This photo looks blurred. Hold the phone still and take it again for sharp edges.</p>
      )}
      <ErrorNote message={scan.error} />
      <div className="scanner-actions">
        <button
          type="button"
          className="primary"
          disabled={saving || !cornersValid(scan.corners)}
          onClick={() => void scan.confirm()}
        >
          {saving ? "Saving…" : "Use this tile"}
        </button>
        <button type="button" className="ghost" disabled={saving} onClick={scan.wholePhoto}>
          Whole photo
        </button>
        <button type="button" className="ghost" disabled={saving} onClick={scan.asItIs}>
          Use the photo as it is
        </button>
        <button type="button" className="ghost" onClick={scan.close}>
          Cancel
        </button>
      </div>
    </>
  );
}

/** The tile scanner, full screen: the camera with a live outline, then the four corners. */
export function TileScanner({ scan }: { scan: TileScan }) {
  if (scan.step === "closed") return null;
  return (
    <div className="scanner" role="dialog" aria-modal="true" aria-label="Scan a tile">
      <div className="scanner-body">
        <h2>Scan a tile</h2>
        {scan.step === "camera" && <CameraStep scan={scan} />}
        {scan.step === "finding" && (
          <>
            <p className="hint">Finding the tile…</p>
            <div className="scanner-actions">
              <button type="button" className="ghost" onClick={scan.close}>
                Cancel
              </button>
            </div>
          </>
        )}
        {(scan.step === "adjust" || scan.step === "saving") && <CornerStep scan={scan} />}
      </div>
    </div>
  );
}
