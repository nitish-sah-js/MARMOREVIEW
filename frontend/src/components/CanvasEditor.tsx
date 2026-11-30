import { useEffect, useRef, useState } from "react";
import type { Layout, LoopMode, Pt } from "../api";
import { gridSegments, periodSegments, quadIsValid } from "../lib/homography";
import { fitScale } from "../lib/scale";

export interface ClickPoint {
  x: number;
  y: number;
  label: 0 | 1;
}

/** click = include / exclude points; the loop tools draw a freehand loop; edge draws a
 * straight line the selection's edge is made straight along. */
export type EditTool = "click" | LoopMode | "edge";
/** How a loop tool's shape is drawn: a freehand circle, or points joined by lines. */
export type LoopShape = "freehand" | "points";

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
  tool: EditTool;
  shape: LoopShape;
  /** the points shape being drawn (image px) */
  draft: Pt[];
  onDraftPoint: (p: Pt) => void;
  /** the user tapped the first point again: close the shape */
  onDraftClose: () => void;
  onAddPoint: (p: ClickPoint) => void;
  /** a finished loop (image px), drawn with one of the loop tools */
  onLoop: (polygon: Pt[]) => void;
  /** a straight line drawn with the edge tool (image px) */
  onEdge: (line: [Pt, Pt]) => void;
  onQuadChange: (quad: Pt[]) => void;
  onMeasure: (line: [Pt, Pt]) => void;
  /** size of every dot (corners, points, line ends) and of its grab radius; 1 = the default */
  dotScale?: number;
}

const HANDLE_PX = 16; // grab radius in screen px (at dotScale 1)
const MIN_HANDLE_PX = 6; // a dot shrunk this far can still be grabbed
const LOOP_STEP_PX = 2; // loop points at least this far apart (screen px)
const MIN_LOOP_POINTS = 8;
const MIN_LOOP_AREA = 0.001; // fraction of the photo: smaller loops are a slip
const MAX_LOOP_POINTS = 2000; // the API's limit
const LOOP_COLOR: Record<LoopMode, string> = { redraw: "#22c55e", add: "#22c55e", cut: "#ef4444" };
const EDGE_COLOR = "#38bdf8";
const MIN_EDGE_SCREEN_PX = 12; // shorter edge lines are a slip

/** Room photo with mask overlay, click points or a freehand loop, a draggable perspective quad with its tile grid, and a measuring line. */
export function CanvasEditor(props: Props) {
  const { imageUrl, width, height, overlay, points, quad, planeSize, grid, measuring, measure, tool, shape, draft } = props;
  const dot = props.dotScale ?? 1;
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [img, setImg] = useState<HTMLImageElement | null>(null);
  const [overlayImg, setOverlayImg] = useState<HTMLImageElement | null>(null);
  const [dragQuad, setDragQuad] = useState<Pt[] | null>(null);
  const [dragLine, setDragLine] = useState<[Pt, Pt] | null>(null);
  const [edgeLine, setEdgeLine] = useState<[Pt, Pt] | null>(null); // the edge being drawn
  const drag = useRef<{ index: number } | null>(null);
  // The loop being drawn lives in a ref (pointer events outpace renders); `loopTick` redraws.
  const loopRef = useRef<Pt[] | null>(null);
  const [loopTick, setLoopTick] = useState(0);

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
    const scale = fitScale(width, c.getBoundingClientRect().width);

    if (shownQuad && grid) {
      const [w, h] = planeSize(shownQuad, dragQuad !== null);
      const spec = { quad: shownQuad, widthMm: w, heightMm: h, ...grid };
      if (grid.layout === "continuous") {
        // A continuous slab has no joints: the faint lines show where the
        // pattern repeats (the backend blends the slab's edges into one sheet).
        ctx.strokeStyle = "rgba(120, 180, 255, 0.55)";
        ctx.lineWidth = 1 * scale;
        ctx.beginPath();
        for (const [p, q] of periodSegments(spec)) {
          ctx.moveTo(p[0], p[1]);
          ctx.lineTo(q[0], q[1]);
        }
        ctx.stroke();
      } else {
        ctx.strokeStyle = "rgba(255, 255, 255, 0.85)";
        ctx.lineWidth = 1.2 * scale;
        ctx.beginPath();
        for (const [p, q] of gridSegments(spec)) {
          ctx.moveTo(p[0], p[1]);
          ctx.lineTo(q[0], q[1]);
        }
        ctx.stroke();
      }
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
        ctx.arc(x, y, 8 * dot * scale, 0, Math.PI * 2);
        ctx.fillStyle = "#ffcc33";
        ctx.fill();
        ctx.strokeStyle = "#1a1a1a";
        ctx.lineWidth = ring(dot) * scale;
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
        ctx.arc(x, y, 5 * dot * scale, 0, Math.PI * 2);
        ctx.fillStyle = "#ff3b8d";
        ctx.fill();
      }
    }
    for (const p of points) {
      ctx.beginPath();
      ctx.arc(p.x, p.y, 7 * dot * scale, 0, Math.PI * 2);
      ctx.fillStyle = p.label ? "#22c55e" : "#ef4444";
      ctx.fill();
      ctx.strokeStyle = "#fff";
      ctx.lineWidth = ring(dot) * scale;
      ctx.stroke();
    }
    if (edgeLine) {
      const [a, b] = edgeLine;
      ctx.lineCap = "round";
      ctx.lineWidth = 5 * scale;
      ctx.strokeStyle = "#fff";
      ctx.beginPath();
      ctx.moveTo(...a);
      ctx.lineTo(...b);
      ctx.stroke();
      ctx.lineWidth = 2.5 * scale;
      ctx.strokeStyle = EDGE_COLOR;
      ctx.stroke();
      ctx.lineCap = "butt";
      for (const [x, y] of edgeLine) {
        ctx.beginPath();
        ctx.arc(x, y, 6 * dot * scale, 0, Math.PI * 2);
        ctx.fillStyle = EDGE_COLOR;
        ctx.fill();
        ctx.lineWidth = ring(dot) * scale;
        ctx.strokeStyle = "#fff";
        ctx.stroke();
      }
    }
    const loop = loopRef.current;
    if (loop && loop.length > 1 && tool !== "click" && tool !== "edge") {
      ctx.beginPath();
      loop.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
      ctx.globalAlpha = 0.18;
      ctx.fillStyle = LOOP_COLOR[tool];
      ctx.fill();
      ctx.globalAlpha = 1;
      ctx.lineWidth = 3 * scale;
      ctx.strokeStyle = "#fff";
      ctx.stroke();
      ctx.lineWidth = 2 * scale;
      ctx.strokeStyle = LOOP_COLOR[tool];
      ctx.stroke();
      // the closing edge the loop will get
      ctx.setLineDash([6 * scale, 5 * scale]);
      ctx.beginPath();
      ctx.moveTo(...loop[loop.length - 1]);
      ctx.lineTo(...loop[0]);
      ctx.stroke();
      ctx.setLineDash([]);
    }
    if (draft.length && tool !== "click" && tool !== "edge") {
      const color = LOOP_COLOR[tool];
      ctx.beginPath();
      draft.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
      if (draft.length > 2) {
        ctx.globalAlpha = 0.18;
        ctx.fillStyle = color;
        ctx.fill();
        ctx.globalAlpha = 1;
      }
      ctx.lineWidth = 3 * scale;
      ctx.strokeStyle = "#fff";
      ctx.stroke();
      ctx.lineWidth = 2 * scale;
      ctx.strokeStyle = color;
      ctx.stroke();
      if (draft.length > 1) {
        ctx.setLineDash([6 * scale, 5 * scale]);
        ctx.beginPath();
        ctx.moveTo(...draft[draft.length - 1]);
        ctx.lineTo(...draft[0]);
        ctx.stroke();
        ctx.setLineDash([]);
      }
      draft.forEach(([x, y], i) => {
        ctx.beginPath();
        ctx.arc(x, y, (i === 0 ? 8 : 5) * dot * scale, 0, Math.PI * 2);
        ctx.fillStyle = i === 0 ? "#fff" : color;
        ctx.fill();
        ctx.lineWidth = ring(dot) * scale;
        ctx.strokeStyle = i === 0 ? color : "#fff";
        ctx.stroke();
      });
    }
  }, [img, overlayImg, points, shownQuad, shownLine, grid, planeSize, dragQuad, width, height, tool, loopTick, draft, edgeLine, dot]);

  function toImage(e: React.PointerEvent): { x: number; y: number; scale: number } {
    const r = canvasRef.current!.getBoundingClientRect();
    const scale = fitScale(width, r.width);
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
      const idx = quad.findIndex(([qx, qy]) => Math.hypot(qx - x, qy - y) < grabPx(dot) * scale);
      if (idx >= 0) {
        drag.current = { index: idx };
        setDragQuad(quad.map((p) => [...p] as Pt));
        (e.target as Element).setPointerCapture(e.pointerId);
        return;
      }
    }
    if (tool === "edge") {
      if (e.button !== 0) return;
      setEdgeLine([[x, y], [x, y]]);
      (e.target as Element).setPointerCapture(e.pointerId);
      return;
    }
    if (tool !== "click" && shape === "points") {
      if (e.button !== 0) return;
      const [fx, fy] = draft[0] ?? [Infinity, Infinity];
      if (draft.length >= 3 && Math.hypot(fx - x, fy - y) < grabPx(dot) * scale) props.onDraftClose();
      else props.onDraftPoint([x, y]);
      return;
    }
    if (tool !== "click") {
      if (e.button !== 0) return;
      loopRef.current = [[x, y]];
      setLoopTick((t) => t + 1);
      (e.target as Element).setPointerCapture(e.pointerId);
      return;
    }
    const exclude = e.button === 2 || e.shiftKey;
    props.onAddPoint({ x, y, label: exclude ? 0 : 1 });
  }

  function onPointerMove(e: React.PointerEvent) {
    const { x, y, scale } = toImage(e);
    const loop = loopRef.current;
    if (loop) {
      const [lx, ly] = loop[loop.length - 1];
      if (Math.hypot(x - lx, y - ly) >= LOOP_STEP_PX * scale) {
        loop.push([x, y]);
        setLoopTick((t) => t + 1);
      }
      return;
    }
    if (edgeLine) {
      setEdgeLine([edgeLine[0], [x, y]]);
      return;
    }
    if (dragLine) {
      setDragLine([dragLine[0], [x, y]]);
      return;
    }
    if (!drag.current || !dragQuad) return;
    const next = dragQuad.map((p, i) => (i === drag.current!.index ? ([x, y] as Pt) : p));
    // A crossed or folded quad has no meaningful perspective: keep the last valid shape.
    if (quadIsValid(next)) setDragQuad(next);
  }

  function onPointerUp(e: React.PointerEvent) {
    if (edgeLine) {
      const [[x1, y1], [x2, y2]] = edgeLine;
      setEdgeLine(null);
      const { scale } = toImage(e);
      if (e.type !== "pointercancel" && Math.hypot(x2 - x1, y2 - y1) >= MIN_EDGE_SCREEN_PX * scale) props.onEdge(edgeLine);
      return;
    }
    const loop = loopRef.current;
    if (loop) {
      loopRef.current = null;
      setLoopTick((t) => t + 1);
      if (loop.length >= MIN_LOOP_POINTS && Math.abs(polygonArea(loop)) >= MIN_LOOP_AREA * width * height) {
        const step = Math.ceil(loop.length / MAX_LOOP_POINTS);
        props.onLoop(step > 1 ? loop.filter((_, i) => i % step === 0) : loop);
      }
      return;
    }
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

/** grab / tap radius of a dot (screen px) */
export const grabPx = (dot: number) => Math.max(MIN_HANDLE_PX, HANDLE_PX * dot);
/** the outline around a dot (screen px): thinner with the dot, so a small dot is not all outline */
const ring = (dot: number) => Math.max(1, 2 * Math.min(1, dot));

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

/** Signed area of a closed polygon (shoelace). */
function polygonArea(poly: Pt[]): number {
  let a = 0;
  for (let i = 0; i < poly.length; i++) {
    const [x1, y1] = poly[i];
    const [x2, y2] = poly[(i + 1) % poly.length];
    a += x1 * y2 - x2 * y1;
  }
  return a / 2;
}
