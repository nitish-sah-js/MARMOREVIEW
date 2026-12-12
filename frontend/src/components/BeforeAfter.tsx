import { useRef, useState, type PointerEvent as ReactPointerEvent } from "react";

/** How far (px) a finger moves before the gesture counts as a drag of the divider or a scroll. */
const DECIDE_PX = 6;

/** What the pointer that went down on the photo is doing. A finger that moves mostly
 *  up or down is scrolling the page (`touch-action: pan-y` hands that to the browser),
 *  so it must not move the divider; one that moves sideways drags it. */
type Gesture = { id: number; x: number; y: number; mode: "pending" | "drag" | "scroll" };

function clampPct(v: number): number {
  return Math.min(100, Math.max(0, v));
}

/** Result image with a draggable divider revealing the original photo on the left.
 *
 *  The frame takes the pointer (drag sideways anywhere on the photo, or tap to jump);
 *  the range input stays, visually hidden, for the keyboard and screen readers. */
export function BeforeAfter({ before, after }: { before: string; after: string }) {
  const [pos, setPos] = useState(50);
  const frame = useRef<HTMLDivElement>(null);
  const gesture = useRef<Gesture | null>(null);

  const moveTo = (clientX: number) => {
    const rect = frame.current?.getBoundingClientRect();
    if (!rect || rect.width <= 0) return;
    setPos(clampPct(((clientX - rect.left) / rect.width) * 100));
  };

  const onPointerDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (e.pointerType === "mouse" && e.button !== 0) return;
    if (e.pointerType === "mouse") {
      // A mouse never scrolls the page by dragging: drag at once, as the range did.
      gesture.current = { id: e.pointerId, x: e.clientX, y: e.clientY, mode: "drag" };
      e.currentTarget.setPointerCapture?.(e.pointerId);
      moveTo(e.clientX);
      e.preventDefault(); // no text selection, no image drag
      return;
    }
    gesture.current = { id: e.pointerId, x: e.clientX, y: e.clientY, mode: "pending" };
  };

  const onPointerMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    const g = gesture.current;
    if (!g || g.id !== e.pointerId || g.mode === "scroll") return;
    if (g.mode === "pending") {
      const dx = Math.abs(e.clientX - g.x);
      const dy = Math.abs(e.clientY - g.y);
      if (Math.max(dx, dy) < DECIDE_PX) return;
      if (dy >= dx) {
        g.mode = "scroll";
        return;
      }
      g.mode = "drag";
      e.currentTarget.setPointerCapture?.(e.pointerId);
    }
    moveTo(e.clientX);
  };

  const onPointerUp = (e: ReactPointerEvent<HTMLDivElement>) => {
    const g = gesture.current;
    if (!g || g.id !== e.pointerId) return;
    if (g.mode === "pending") moveTo(e.clientX); // a tap: the divider jumps there
    gesture.current = null;
  };

  const onPointerCancel = (e: ReactPointerEvent<HTMLDivElement>) => {
    // the browser took the gesture (a scroll): nothing moves
    if (gesture.current?.id === e.pointerId) gesture.current = null;
  };

  return (
    <div
      ref={frame}
      className="compare"
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerCancel}
    >
      <img src={after} alt="Room with marble" draggable={false} />
      <img
        src={before}
        alt="Original room"
        className="compare-before"
        draggable={false}
        style={{ clipPath: `inset(0 ${100 - pos}% 0 0)` }}
      />
      {/* over the pictures, so a press on the slider is not a press on an image (a long press
          opens the phone's own image menu) */}
      <div className="compare-hit" aria-hidden="true" />
      <span className="compare-tag left">Before</span>
      <span className="compare-tag right">After</span>
      <input
        className="compare-range"
        aria-label="Compare before and after"
        type="range"
        min={0}
        max={100}
        value={Math.round(pos)}
        onChange={(e) => setPos(Number(e.target.value))}
      />
      <div className="compare-line" style={{ left: `${pos}%` }}>
        <span className="compare-handle" aria-hidden="true" />
      </div>
    </div>
  );
}
