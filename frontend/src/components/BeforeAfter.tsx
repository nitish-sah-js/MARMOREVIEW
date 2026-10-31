import { useState } from "react";

/** Result image with a draggable divider revealing the original photo on the left. */
export function BeforeAfter({ before, after }: { before: string; after: string }) {
  const [pos, setPos] = useState(50);
  return (
    <div className="compare">
      <img src={after} alt="Room with marble" />
      <img src={before} alt="Original room" className="compare-before" style={{ clipPath: `inset(0 ${100 - pos}% 0 0)` }} />
      <div className="compare-line" style={{ left: `${pos}%` }} />
      <span className="compare-tag left">Before</span>
      <span className="compare-tag right">After</span>
      <input
        aria-label="Compare before and after"
        type="range"
        min={0}
        max={100}
        value={pos}
        onChange={(e) => setPos(Number(e.target.value))}
      />
    </div>
  );
}
