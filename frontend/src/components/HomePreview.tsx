import { useRef, useState } from "react";

import { demoPhotoUrl, PREVIEW_ROOMS } from "../lib/demoRooms";

/** The home page's live preview: a room before and after, with a handle to drag, and the
 *  looks to try on it. A showcase of the idea (the "after" is a sample), not a room of the
 *  seller's. */
export function HomePreview() {
  const [roomId, setRoomId] = useState(PREVIEW_ROOMS[0].id);
  const [look, setLook] = useState(0);
  const [split, setSplit] = useState(58);
  const scene = useRef<HTMLDivElement>(null);
  const dragging = useRef(false);

  const room = PREVIEW_ROOMS.find((r) => r.id === roomId) ?? PREVIEW_ROOMS[0];
  const current = room.looks[look % room.looks.length];
  const photo = demoPhotoUrl(current.photo, 1400);

  const moveTo = (clientX: number) => {
    const box = scene.current?.getBoundingClientRect();
    if (!box || box.width === 0) return;
    setSplit(Math.max(4, Math.min(96, ((clientX - box.left) / box.width) * 100)));
  };

  return (
    <div className="home-preview">
      <div className="pv-head">
        <b>Live preview — drag the slider</b>
        <span className="pv-live">● AI ready</span>
      </div>
      <div className="pv-tabs" role="tablist" aria-label="Sample rooms">
        {PREVIEW_ROOMS.map((r) => (
          <button
            key={r.id}
            type="button"
            role="tab"
            aria-selected={r.id === roomId}
            className={r.id === roomId ? "on" : ""}
            onClick={() => {
              setRoomId(r.id);
              setLook(0);
            }}
          >
            {r.label}
          </button>
        ))}
      </div>
      <div
        ref={scene}
        className="pv-scene"
        onPointerDown={(e) => {
          dragging.current = true;
          e.currentTarget.setPointerCapture?.(e.pointerId);
          moveTo(e.clientX);
        }}
        onPointerMove={(e) => dragging.current && moveTo(e.clientX)}
        onPointerUp={() => (dragging.current = false)}
        onPointerCancel={() => (dragging.current = false)}
      >
        <img className="before" src={photo} alt="Room before" draggable={false} />
        <div className="pv-after" style={{ clipPath: `inset(0 0 0 ${split}%)` }}>
          <img src={photo} alt="Room after" draggable={false} />
        </div>
        <span className="pv-tag b">BEFORE</span>
        <span className="pv-tag a">AFTER</span>
        <span className="pv-chip">
          <i />
          Floor detected · 98%
        </span>
        <div className="pv-handle" style={{ left: `${split}%` }}>
          <i>‹›</i>
        </div>
      </div>
      <div className="pv-looks">
        <span className="lbl">Try a look:</span>
        {room.looks.map((l, i) => (
          <button
            key={l.tile}
            type="button"
            className={"pv-sw" + (i === look ? " on" : "")}
            aria-label={l.tile}
            aria-pressed={i === look}
            onClick={() => setLook(i)}
          >
            <img src={demoPhotoUrl(l.photo, 200)} alt="" />
          </button>
        ))}
        <div className="pv-name">
          <b>{current.tile}</b>
          <span>{current.detail}</span>
        </div>
      </div>
    </div>
  );
}
