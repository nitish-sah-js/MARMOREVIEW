import { useEffect, useRef, useState } from "react";
import type { Layout, Pt } from "../api";
import { gridSegments, quadIsValid } from "../homography";

export interface ClickPoint {
  x: number;
  y: number;
  label: 0 | 1;
}

export interface TileGrid {
  tileW: number; // mm
  tileH: number;
  layout: Layout;
  rotationDeg: number;
}

interface Props {
  imageUrl: string;
  width: number; // image px
  height: number;
  overlay: string | null;
  points: ClickPoint[];
  quad: Pt[] | null;
  /** Real size (mm) of the rectangle a quad shows; called live while dragging. */
  planeSize: (quad: Pt[], dragging: boolean) => [number, number];
  grid: TileGrid | null;
  measuring: boolean;
  measure: [Pt, Pt] | null;
  onAddPoint: (p: ClickPoint) => void;
  onQuadChange: (quad: Pt[]) => void;
  onMeasure: (line: [Pt, Pt]) => void;
}

const HANDLE_PX = 16; // grab radius in screen px

/** Room photo with mask overlay, click points, a draggable perspective quad with its tile grid, and a measuring line. */
export function CanvasEditor(props: Props) {
  const { imageUrl, width, height, overlay, points, quad, planeSize, grid, measuring, measure } = props;
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [img, setImg] = useState<HTMLImageElement | null>(null);
  const [overlayImg, setOverlayImg] = useState<HTMLImageElement | null>(null);
  const [dragQuad, setDragQuad] = useState<Pt[] | null>(null);
  const [dragLine, setDragLine] = useState<[Pt, Pt] | null>(null);
  const drag = useRef<{ index: number } | null>(null);

  useEffect(() => loadImage(imageUrl, setImg), [imageUrl]);
  useEffect(() => (overlay ? loadImage(overlay, setOverlayImg) : setOverlayImg(null)), [overlay]);

  const shownQuad = dragQuad ?? quad;
  const shownLine = dragLine ?? measure;

  useEffect(() => {
    const c = canvasRef.current;
    if (!c || !img) return;
    c.width = width;
    c.height = height;
    const ctx = c.getContext("2d")!;
    ctx.drawImage(img, 0, 0, width, height);
    if (overlayImg) ctx.drawImage(overlayImg, 0, 0, width, height);
    const scale = width / c.getBoundingClientRect().width || 1;

    if (shownQuad && grid) {
      const [w, h] = planeSize(shownQuad, dragQuad !== null);
      ctx.strokeStyle = "rgba(255, 255, 255, 0.85)";
      ctx.lineWidth = 1.2 * scale;
      ctx.beginPath();
      for (const [p, q] of gridSegments({ quad: shownQuad, widthMm: w, heightMm: h, ...grid })) {
        ctx.moveTo(p[0], p[1]);
        ctx.lineTo(q[0], q[1]);
      }
      ctx.stroke();
    }
    if (shownQuad) {
      ctx.lineWidth = 2.5 * scale;
      ctx.strokeStyle = "#ffcc33";
      ctx.setLineDash([8 * scale, 6 * scale]);
      ctx.beginPath();
      shownQuad.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
      ctx.closePath();
      ctx.stroke();
      ctx.setLineDash([]);
      for (const [x, y] of shownQuad) {
        ctx.beginPath();
        ctx.arc(x, y, 8 * scale, 0, Math.PI * 2);
        ctx.fillStyle = "#ffcc33";
        ctx.fill();
        ctx.strokeStyle = "#1a1a1a";
        ctx.lineWidth = 2 * scale;
        ctx.stroke();
      }
    }
    if (shownLine) {
      ctx.strokeStyle = "#ff3b8d";
      ctx.lineWidth = 3 * scale;
      ctx.beginPath();
      ctx.moveTo(...shownLine[0]);
      ctx.lineTo(...shownLine[1]);
      ctx.stroke();
      for (const [x, y] of shownLine) {
        ctx.beginPath();
        ctx.arc(x, y, 5 * scale, 0, Math.PI * 2);
        ctx.fillStyle = "#ff3b8d";
        ctx.fill();
      }
    }
    for (const p of points) {
      ctx.beginPath();
      ctx.arc(p.x, p.y, 7 * scale, 0, Math.PI * 2);
      ctx.fillStyle = p.label ? "#22c55e" : "#ef4444";
      ctx.fill();
      ctx.strokeStyle = "#fff";
      ctx.lineWidth = 2 * scale;
      ctx.stroke();
    }
  }, [img, overlayImg, points, shownQuad, shownLine, grid, planeSize, dragQuad, width, height]);

  function toImage(e: React.PointerEvent): { x: number; y: number; scale: number } {
    const r = canvasRef.current!.getBoundingClientRect();
    const scale = width / r.width;
    return { x: clamp((e.clientX - r.left) * scale, 0, width), y: clamp((e.clientY - r.top) * scale, 0, height), scale };
  }

  function onPointerDown(e: React.PointerEvent) {
    const { x, y, scale } = toImage(e);
    if (measuring) {
      setDragLine([[x, y], [x, y]]);
      (e.target as Element).setPointerCapture(e.pointerId);
      return;
    }
    if (quad) {
      const idx = quad.findIndex(([qx, qy]) => Math.hypot(qx - x, qy - y) < HANDLE_PX * scale);
      if (idx >= 0) {
        drag.current = { index: idx };
        setDragQuad(quad.map((p) => [...p] as Pt));
        (e.target as Element).setPointerCapture(e.pointerId);
        return;
      }
    }
    const exclude = e.button === 2 || e.shiftKey;
    props.onAddPoint({ x, y, label: exclude ? 0 : 1 });
  }

  function onPointerMove(e: React.PointerEvent) {
    const { x, y } = toImage(e);
    if (dragLine) {
      setDragLine([dragLine[0], [x, y]]);
      return;
    }
    if (!drag.current || !dragQuad) return;
    const next = dragQuad.map((p, i) => (i === drag.current!.index ? ([x, y] as Pt) : p));
    // A crossed or folded quad has no meaningful perspective: keep the last valid shape.
    if (quadIsValid(next)) setDragQuad(next);
  }

  function onPointerUp() {
    if (dragLine) {
      const [[x1, y1], [x2, y2]] = dragLine;
      if (Math.hypot(x2 - x1, y2 - y1) > 10) props.onMeasure(dragLine);
      setDragLine(null);
      return;
    }
    if (drag.current && dragQuad) props.onQuadChange(dragQuad);
    drag.current = null;
    setDragQuad(null);
  }

  return (
    <canvas
      ref={canvasRef}
      className={"editor-canvas" + (measuring ? " measuring" : "")}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={onPointerUp}
      onContextMenu={(e) => e.preventDefault()}
    />
  );
}

function loadImage(src: string, set: (i: HTMLImageElement) => void) {
  const i = new Image();
  let alive = true;
  i.onload = () => alive && set(i);
  i.src = src;
  return () => {
    alive = false;
  };
}

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
