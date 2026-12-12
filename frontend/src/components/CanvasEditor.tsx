import { useEffect, useRef, useState, type ReactNode } from "react";
import type { Layout, LoopMode, Pt } from "../api";
import { gridSegments, periodSegments, quadIsValid } from "../lib/homography";
import { clampView, fitScale, IDENTITY_VIEW, isZoomed, pinchView, viewTransform, type View } from "../lib/scale";

export interface ClickPoint {
  x: number;
  y: number;
  label: 0 | 1;
}

/** click = include / exclude points; the loop tools draw a freehand loop; edge draws a
 * straight line the selection's edge is made straight along; corners moves the yellow quad's
 * corners (on a touch screen only this tool does: a finger near a corner meant to draw). */
export type EditTool = "click" | LoopMode | "edge" | "corners";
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
  /** the Click tool marks what to leave out (a finger has no right button) */
  exclude?: boolean;
  /** an edit is being made: nothing can be drawn (zooming still works) and `busy` says why */
  locked?: boolean;
  busy?: string | null;
}

const HANDLE_PX = 16; // grab radius in screen px (at dotScale 1)
const MIN_HANDLE_PX = 6; // a dot shrunk this far can still be grabbed with a mouse
const TOUCH_HANDLE_PX = 24; // ... and a fingertip needs at least this
const CORNERS_TOOL_PX = 44; // with the Corners tool nothing else competes for the touch
const TAP_SLOP_PX = 4; // a press that moves further is a drag, not a tap (screen px)
const TOUCH_TAP_SLOP_PX = 10;
const LOOP_STEP_PX = 2; // loop points at least this far apart (screen px)
const MIN_LOOP_POINTS = 8;
const MIN_LOOP_AREA = 0.001; // fraction of the photo: smaller loops are a slip
const MAX_LOOP_POINTS = 2000; // the API's limit
const LOOP_COLOR: Record<LoopMode, string> = { redraw: "#22c55e", add: "#22c55e", cut: "#ef4444" };
const EDGE_COLOR = "#38bdf8";
const MIN_EDGE_SCREEN_PX = 12; // shorter edge lines are a slip
const MIN_MEASURE_PX = 10; // image px

/** What the one drawing pointer is doing, from its pointerdown to its pointerup. */
type Gesture =
  | { kind: "loop"; id: number; pts: Pt[] }
  | { kind: "edge"; id: number; line: [Pt, Pt] }
  | { kind: "measure"; id: number; line: [Pt, Pt] }
  | { kind: "corner"; id: number; index: number; quad: Pt[]; from: Pt; slop: number; moved: boolean }
  | { kind: "tap"; id: number; at: Pt; client: Pt; exclude: boolean; slop: number; moved: boolean }
  | { kind: "point"; id: number; at: Pt; touch: boolean };

/** Room photo with mask overlay, click points or a freehand loop, a draggable perspective quad
 * with its tile grid, and a measuring line. One pointer draws at a time; a second finger drops
 * what the first was drawing and the two pinch-zoom and pan the view.
 *
 * Two stacked canvases: the photo and its overlay (drawn when they load), and a transparent
 * one with everything else (redrawn per frame while a finger moves, which is cheap). */
export function CanvasEditor(props: Props) {
  const { imageUrl, width, height, overlay, tool, shape, measuring, locked = false } = props;
  const dot = props.dotScale ?? 1;
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const liveRef = useRef<HTMLCanvasElement>(null);
  const [img, setImg] = useState<HTMLImageElement | null>(null);
  const [overlayImg, setOverlayImg] = useState<HTMLImageElement | null>(null);
  const gesture = useRef<Gesture | null>(null);
  const zoom = useZoom();
  const latest = useRef(props);
  latest.current = props;

  useEffect(() => loadImage(imageUrl, setImg), [imageUrl]);
  useEffect(() => (overlay ? loadImage(overlay, setOverlayImg) : setOverlayImg(null)), [overlay]);

  // The photo layer: only when the photo or the overlay change.
  useEffect(() => {
    const c = canvasRef.current;
    if (!c || !img) return;
    const ctx = c.getContext("2d")!;
    ctx.drawImage(img, 0, 0, width, height);
    if (overlayImg) ctx.drawImage(overlayImg, 0, 0, width, height);
  }, [img, overlayImg, width, height]);

  /** Redraw the vector layer from the latest props and the gesture in progress. */
  function drawLive() {
    const c = liveRef.current;
    if (!c) return;
    const ctx = c.getContext("2d");
    if (!ctx) return;
    const p = latest.current;
    const scale = fitScale(p.width, c.getBoundingClientRect().width);
    paintLive(ctx, scale, p, gesture.current);
  }
  const frame = useRef(0);
  function scheduleDraw() {
    if (frame.current) return;
    frame.current = nextFrame(() => {
      frame.current = 0;
      drawLive();
    });
  }
  useEffect(() => () => cancelFrame(frame.current), []);
  // Every render (new props, a zoom step, a resize) redraws the vector layer.
  useEffect(() => drawLive());

  function toImage(e: React.PointerEvent): { x: number; y: number; scale: number } {
    const r = canvasRef.current!.getBoundingClientRect();
    const scale = fitScale(width, r.width);
    return { x: clamp((e.clientX - r.left) * scale, 0, width), y: clamp((e.clientY - r.top) * scale, 0, height), scale };
  }

  /** Drop the gesture in progress: nothing is sent. */
  function cancel() {
    gesture.current = null;
    drawLive();
  }

  function onPointerDown(e: React.PointerEvent) {
    if (zoom.down(e)) {
      cancel(); // a second finger: the stroke was the start of a pinch
      return;
    }
    if (zoom.held() || gesture.current || locked) return;
    const mouse = e.pointerType === "mouse";
    const touch = !mouse;
    const { x, y, scale } = toImage(e);
    const id = e.pointerId;
    const quad = props.quad;
    let g: Gesture | null = null;
    if (measuring) {
      g = { kind: "measure", id, line: [[x, y], [x, y]] };
    } else if (quad && (tool === "corners" || mouse)) {
      // A mouse grabs a corner with any tool (as it always did); a finger only with Corners.
      const reach = (tool === "corners" && touch ? CORNERS_TOOL_PX : grabPx(dot, touch)) * scale;
      const index = nearest(quad, [x, y], reach);
      const slop = (touch ? TOUCH_TAP_SLOP_PX : TAP_SLOP_PX) * scale;
      if (index >= 0) g = { kind: "corner", id, index, quad: quad.map((p) => [...p] as Pt), from: quad[index], slop, moved: false };
    }
    if (!g && !measuring && tool !== "corners") {
      if (tool === "click") {
        if (mouse && e.button !== 0 && e.button !== 2) return;
        const exclude = !!props.exclude || e.button === 2 || e.shiftKey;
        g = { kind: "tap", id, at: [x, y], client: [e.clientX, e.clientY], exclude, slop: touch ? TOUCH_TAP_SLOP_PX : TAP_SLOP_PX, moved: false };
      } else {
        if (e.button !== 0) return;
        if (tool === "edge") g = { kind: "edge", id, line: [[x, y], [x, y]] };
        else if (shape === "points") g = { kind: "point", id, at: [x, y], touch };
        else g = { kind: "loop", id, pts: [[x, y]] };
      }
    }
    if (!g) return;
    gesture.current = g;
    (e.target as Element).setPointerCapture?.(id);
    scheduleDraw();
  }

  function onPointerMove(e: React.PointerEvent) {
    if (zoom.move(e)) return;
    const g = gesture.current;
    if (!g || g.id !== e.pointerId) return;
    const { x, y, scale } = toImage(e);
    switch (g.kind) {
      case "loop": {
        const [lx, ly] = g.pts[g.pts.length - 1];
        if (Math.hypot(x - lx, y - ly) < LOOP_STEP_PX * scale) return;
        g.pts.push([x, y]);
        break;
      }
      case "edge":
      case "measure":
        g.line = [g.line[0], [x, y]];
        break;
      case "corner": {
        // A tap (or a finger's jitter) on a corner moves nothing: the quad stays "not edited".
        if (!g.moved && dist(g.from, [x, y]) <= g.slop) return;
        const next = g.quad.map((p, i) => (i === g.index ? ([x, y] as Pt) : p));
        // A crossed or folded quad has no meaningful perspective: keep the last valid shape.
        if (quadIsValid(next)) {
          g.quad = next;
          g.moved = true;
        }
        break;
      }
      case "tap":
        if (Math.hypot(e.clientX - g.client[0], e.clientY - g.client[1]) > g.slop) g.moved = true;
        return;
      case "point":
        g.at = [x, y]; // the point follows the finger until it lifts
        break;
    }
    scheduleDraw();
  }

  function onPointerUp(e: React.PointerEvent) {
    if (zoom.up(e)) return; // a finger of a pinch: its stroke was dropped when the pinch began
    const g = gesture.current;
    if (!g || g.id !== e.pointerId) return;
    gesture.current = null;
    const { x, y, scale } = toImage(e); // the release point ends the line, not the last move
    const end: Pt = [x, y];
    switch (g.kind) {
      case "edge": {
        const line: [Pt, Pt] = [g.line[0], end];
        if (dist(line[0], end) >= MIN_EDGE_SCREEN_PX * scale) props.onEdge(line);
        break;
      }
      case "measure": {
        const line: [Pt, Pt] = [g.line[0], end];
        if (dist(line[0], end) > MIN_MEASURE_PX) props.onMeasure(line);
        break;
      }
      case "loop": {
        const loop = g.pts;
        if (dist(loop[loop.length - 1], end) >= LOOP_STEP_PX * scale) loop.push(end);
        if (loop.length >= MIN_LOOP_POINTS && Math.abs(polygonArea(loop)) >= MIN_LOOP_AREA * width * height) {
          const step = Math.ceil(loop.length / MAX_LOOP_POINTS);
          props.onLoop(step > 1 ? loop.filter((_, i) => i % step === 0) : loop);
        }
        break;
      }
      case "corner": {
        if (!g.moved && dist(g.from, end) <= g.slop) break; // a tap on a corner: nothing moved
        const next = g.quad.map((p, i) => (i === g.index ? end : p));
        props.onQuadChange(quadIsValid(next) ? next : g.quad);
        break;
      }
      case "tap":
        if (!g.moved) props.onAddPoint({ x: g.at[0], y: g.at[1], label: g.exclude ? 0 : 1 });
        break;
      case "point": {
        const draft = props.draft;
        const first = draft[0];
        if (first && draft.length >= 3 && dist(first, end) < grabPx(dot, g.touch) * scale) props.onDraftClose();
        else props.onDraftPoint(end);
        break;
      }
    }
    drawLive();
  }

  function onPointerCancel(e: React.PointerEvent) {
    zoom.up(e);
    if (gesture.current?.id === e.pointerId) cancel(); // the browser took the pointer: nothing is sent
  }

  return (
    <ZoomBox
      zoom={zoom}
      className={locked ? " locked" : ""}
      over={props.busy ? <div className="editor-busy" role="status">{props.busy}</div> : null}
    >
      <canvas
        ref={canvasRef}
        width={width}
        height={height}
        className={"editor-canvas" + (measuring ? " measuring" : "") + (locked ? " locked" : "")}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerCancel}
        onContextMenu={(e) => e.preventDefault()}
      />
      <canvas ref={liveRef} width={width} height={height} className="editor-canvas editor-live" aria-hidden />
    </ZoomBox>
  );
}

/** Everything but the photo: the tile grid, the quad, the measuring line, the click points,
 * the edge line, the loop and the points shape (with the gesture in progress). */
function paintLive(ctx: CanvasRenderingContext2D, scale: number, p: Props, g: Gesture | null) {
  const { width, height, points, grid, planeSize, tool } = p;
  const dot = p.dotScale ?? 1;
  ctx.clearRect(0, 0, width, height);
  const dragging = g?.kind === "corner";
  const quad = g?.kind === "corner" ? g.quad : p.quad;
  const line = g?.kind === "measure" ? g.line : p.measure;

  if (quad && grid) {
    const [w, h] = planeSize(quad, dragging);
    const spec = { quad, widthMm: w, heightMm: h, ...grid };
    if (grid.layout === "continuous") {
      // A continuous slab has no joints: the faint lines show where the
      // pattern repeats (the backend blends the slab's edges into one sheet).
      ctx.strokeStyle = "rgba(120, 180, 255, 0.55)";
      ctx.lineWidth = 1 * scale;
      strokeSegments(ctx, periodSegments(spec));
    } else {
      ctx.strokeStyle = "rgba(255, 255, 255, 0.85)";
      ctx.lineWidth = 1.2 * scale;
      strokeSegments(ctx, gridSegments(spec));
    }
  }
  if (quad) {
    ctx.lineWidth = 2.5 * scale;
    ctx.strokeStyle = "#ffcc33";
    ctx.setLineDash([8 * scale, 6 * scale]);
    ctx.beginPath();
    quad.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
    ctx.closePath();
    ctx.stroke();
    ctx.setLineDash([]);
    for (const [x, y] of quad) {
      ctx.beginPath();
      ctx.arc(x, y, 8 * dot * scale, 0, Math.PI * 2);
      ctx.fillStyle = "#ffcc33";
      ctx.fill();
      ctx.strokeStyle = "#1a1a1a";
      ctx.lineWidth = ring(dot) * scale;
      ctx.stroke();
    }
  }
  if (line) {
    ctx.strokeStyle = "#ff3b8d";
    ctx.lineWidth = 3 * scale;
    ctx.beginPath();
    ctx.moveTo(...line[0]);
    ctx.lineTo(...line[1]);
    ctx.stroke();
    for (const [x, y] of line) {
      ctx.beginPath();
      ctx.arc(x, y, 5 * dot * scale, 0, Math.PI * 2);
      ctx.fillStyle = "#ff3b8d";
      ctx.fill();
    }
  }
  for (const pt of points) {
    ctx.beginPath();
    ctx.arc(pt.x, pt.y, 7 * dot * scale, 0, Math.PI * 2);
    ctx.fillStyle = pt.label ? "#22c55e" : "#ef4444";
    ctx.fill();
    ctx.strokeStyle = "#fff";
    ctx.lineWidth = ring(dot) * scale;
    ctx.stroke();
  }
  if (g?.kind === "edge") {
    const [a, b] = g.line;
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
    for (const [x, y] of g.line) {
      ctx.beginPath();
      ctx.arc(x, y, 6 * dot * scale, 0, Math.PI * 2);
      ctx.fillStyle = EDGE_COLOR;
      ctx.fill();
      ctx.lineWidth = ring(dot) * scale;
      ctx.strokeStyle = "#fff";
      ctx.stroke();
    }
  }
  if (tool === "click" || tool === "edge" || tool === "corners") return;
  const color = LOOP_COLOR[tool];
  if (g?.kind === "loop" && g.pts.length > 1) {
    const loop = g.pts;
    ctx.beginPath();
    loop.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
    ctx.globalAlpha = 0.18;
    ctx.fillStyle = color;
    ctx.fill();
    ctx.globalAlpha = 1;
    ctx.lineWidth = 3 * scale;
    ctx.strokeStyle = "#fff";
    ctx.stroke();
    ctx.lineWidth = 2 * scale;
    ctx.strokeStyle = color;
    ctx.stroke();
    // the closing edge the loop will get
    ctx.setLineDash([6 * scale, 5 * scale]);
    ctx.beginPath();
    ctx.moveTo(...loop[loop.length - 1]);
    ctx.lineTo(...loop[0]);
    ctx.stroke();
    ctx.setLineDash([]);
  }
  // The points shape, with the point a finger is placing (it lands where the finger lifts).
  const draft = g?.kind === "point" ? [...p.draft, g.at] : p.draft;
  if (draft.length) {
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
}

function strokeSegments(ctx: CanvasRenderingContext2D, segments: Iterable<[Pt, Pt]>) {
  ctx.beginPath();
  for (const [p, q] of segments) {
    ctx.moveTo(p[0], p[1]);
    ctx.lineTo(q[0], q[1]);
  }
  ctx.stroke();
}

/** The two-finger zoom of an editor's canvas: the view, the box it is clipped to, and the
 * pointer handlers the canvas passes every event through first. Only touch pointers pinch;
 * a mouse and a pen draw. */
export interface Zoom {
  view: View;
  boxRef: React.RefObject<HTMLDivElement>;
  /** Bumped when the canvas's size on screen may have changed (a pinch ended, a reset, the box
   *  was resized or the phone turned): what is drawn at a fixed screen size is redrawn. */
  frame: number;
  /** A pointer went down. True when it is a second finger: the caller drops its own gesture. */
  down: (e: React.PointerEvent) => boolean;
  /** True when the pointer is a finger of a pinch (or still down after one): not the caller's. */
  move: (e: React.PointerEvent) => boolean;
  up: (e: React.PointerEvent) => boolean;
  /** Fingers are pinching, or one is still down after a pinch: nothing may start drawing. */
  held: () => boolean;
  reset: () => void;
}

export function useZoom(): Zoom {
  const boxRef = useRef<HTMLDivElement>(null);
  const [view, setView] = useState<View>(IDENTITY_VIEW);
  const [frame, setFrame] = useState(0);
  const viewRef = useRef(view);
  const touches = useRef(new Map<number, [number, number]>());
  const pinch = useRef<{ a: number; b: number; a0: [number, number]; b0: [number, number]; start: View } | null>(null);
  const holding = useRef(false); // a pinch began since no finger was last down

  function apply(v: View) {
    viewRef.current = v;
    setView(v);
  }
  function size(): [number, number] {
    const b = boxRef.current;
    return [b?.clientWidth ?? 0, b?.clientHeight ?? 0];
  }
  function at(e: React.PointerEvent): [number, number] {
    const r = boxRef.current?.getBoundingClientRect();
    return [e.clientX - (r?.left ?? 0), e.clientY - (r?.top ?? 0)];
  }

  // A resize (or the phone turned): keep the view inside the box and redraw at the new size.
  useEffect(() => {
    const box = boxRef.current;
    if (!box || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(() => {
      const [w, h] = size();
      apply(clampView(viewRef.current, w, h));
      setFrame((f) => f + 1);
    });
    ro.observe(box);
    return () => ro.disconnect();
  }, []);

  return {
    view,
    boxRef,
    frame,
    down(e) {
      if (e.pointerType !== "touch") return false;
      touches.current.set(e.pointerId, at(e));
      if (touches.current.size < 2) return false;
      holding.current = true;
      if (!pinch.current) {
        const [[a, a0], [b, b0]] = [...touches.current];
        pinch.current = { a, b, a0, b0, start: viewRef.current };
      }
      return true;
    },
    move(e) {
      if (!touches.current.has(e.pointerId)) return false;
      touches.current.set(e.pointerId, at(e));
      const p = pinch.current;
      if (p && (e.pointerId === p.a || e.pointerId === p.b)) {
        const [w, h] = size();
        apply(pinchView(p.start, p.a0, p.b0, touches.current.get(p.a)!, touches.current.get(p.b)!, w, h));
      }
      return holding.current;
    },
    up(e) {
      if (!touches.current.delete(e.pointerId)) return false;
      const was = holding.current;
      const p = pinch.current;
      if (p && (e.pointerId === p.a || e.pointerId === p.b)) {
        pinch.current = null;
        setFrame((f) => f + 1);
      }
      if (!touches.current.size) holding.current = false;
      return was;
    },
    held: () => holding.current,
    reset() {
      apply(IDENTITY_VIEW);
      setFrame((f) => f + 1);
    },
  };
}

/** The box an editor's canvas is zoomed in: it clips the zoomed canvas, and holds the
 * "Reset zoom" button and anything shown over the canvas (`over`). */
export function ZoomBox(props: { zoom: Zoom; children: ReactNode; over?: ReactNode; className?: string }) {
  const { zoom } = props;
  return (
    <div className={"editor-viewport" + (props.className ?? "")} ref={zoom.boxRef}>
      <div className="editor-zoom" style={{ transform: viewTransform(zoom.view) }}>
        {props.children}
      </div>
      {props.over}
      {isZoomed(zoom.view) && (
        <button type="button" className="zoom-reset small" onClick={zoom.reset}>
          Reset zoom
        </button>
      )}
    </div>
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

/** grab / tap radius of a dot (screen px); a finger gets at least TOUCH_HANDLE_PX */
const grabPx = (dot: number, touch = false) => Math.max(touch ? TOUCH_HANDLE_PX : MIN_HANDLE_PX, HANDLE_PX * dot);
/** the outline around a dot (screen px): thinner with the dot, so a small dot is not all outline */
const ring = (dot: number) => Math.max(1, 2 * Math.min(1, dot));

/** The quad corner nearest `p` within `reach` (image px), else -1. */
function nearest(quad: Pt[], p: Pt, reach: number): number {
  let best = -1;
  let bestD = reach;
  quad.forEach((q, i) => {
    const d = dist(q, p);
    if (d < bestD) {
      best = i;
      bestD = d;
    }
  });
  return best;
}

const dist = (a: Pt, b: Pt) => Math.hypot(b[0] - a[0], b[1] - a[1]);
const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

const nextFrame = (f: () => void): number =>
  typeof requestAnimationFrame === "function" ? requestAnimationFrame(f) : (setTimeout(f, 16) as unknown as number);
const cancelFrame = (id: number) => {
  if (!id) return;
  if (typeof cancelAnimationFrame === "function") cancelAnimationFrame(id);
  else clearTimeout(id);
};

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
