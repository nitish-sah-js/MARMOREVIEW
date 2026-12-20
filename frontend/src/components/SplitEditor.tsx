import { useEffect, useMemo, useRef, useState } from "react";
import type { Pt } from "../api";
import { guideDots, halfLines, snapToHalf } from "../lib/halfLines";
import { keepSense, keyAt, MAX_LINES, partMap, type PartInfo, type SplitLine } from "../lib/partition";
import { fitScale } from "../lib/scale";
import { useZoom, ZoomBox } from "./CanvasEditor";

export type SplitTool = "draw" | "pick";

interface Props {
  imageUrl: string; // what to draw on (the result, or the photo)
  maskUrl: string; // the surface's alpha (grey PNG)
  width: number; // image px
  height: number;
  lines: SplitLine[];
  selected: string | null;
  tool: SplitTool;
  onAddLine: (line: SplitLine) => void;
  /** line `index` dragged to a new place (an end, or the whole line) */
  onMoveLine: (index: number, line: SplitLine) => void;
  /** a change is being saved: no new edits, a moved line shows where it was dropped */
  busy?: boolean;
  /** straightens a drawn line (to the surface's own directions) */
  snap?: (line: SplitLine) => SplitLine;
  /** the surface's own plane: while drawing, its two middles are shown as guides */
  plane?: { quad: Pt[]; width_mm: number; height_mm: number };
  onPick: (key: string) => void;
  /** the parts the surface has with the current lines */
  onParts?: (parts: PartInfo[]) => void;
}

const PALETTE = [
  [56, 132, 255],
  [255, 149, 0],
  [52, 199, 89],
  [255, 59, 48],
  [175, 82, 222],
  [0, 199, 190],
  [255, 204, 0],
  [255, 45, 85],
];
const MIN_LINE_PX = 5;
// grab distances in screen px (converted to image px by the canvas's scale); a fingertip
// covers more than a mouse pointer, and a missed grab starts a new line
const HANDLE_GRAB = 18;
const LINE_GRAB = 12;
const TOUCH_HANDLE_GRAB = 28;
const TOUCH_LINE_GRAB = 24;
// this near a half guide (screen px), a line drawn or dropped along it goes onto it
const HALF_SNAP = 12;
const TOUCH_HALF_SNAP = 20;
const DRAG_START = 4;
const TOUCH_DRAG_START = 10;

type Grab = "a" | "b" | "line";
interface Drag {
  id: number; // the pointer dragging it
  index: number;
  grab: Grab;
  from: [number, number]; // where the pointer went down (image px)
  orig: SplitLine;
  line: SplitLine; // where it is now
  moved: boolean;
}

/** A press that is not a drag of a line: it picks a part, starts a line ("first": it set the
 * line's start) or ends one ("second": the start was set by an earlier tap). */
interface Press {
  id: number;
  kind: "pick" | "first" | "second";
  from: [number, number];
  slop: number; // image px a press may move and still be a tap
}

/** The room with one surface split into parts: each part tinted and numbered, the split
 * lines drawn with a handle at each end. Draw: press, drag and release for a line (or tap its
 * two ends); it cuts the whole surface. Pick: tap a part. In both, drag a handle to move that
 * end or a line to move it whole. Two fingers zoom and pan (and drop what one was doing). */
export function SplitEditor(props: Props) {
  const { imageUrl, maskUrl, width, height, selected, tool, plane, busy = false } = props;
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [img, setImg] = useState<HTMLImageElement | null>(null);
  const [mask, setMask] = useState<Uint8ClampedArray | null>(null);
  const [start, setStart] = useState<[number, number] | null>(null);
  const [hover, setHover] = useState<[number, number] | null>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
  const press = useRef<Press | null>(null);
  const byTouch = useRef(false); // what drew last: a finger is less exact than a mouse
  const zoom = useZoom();
  // A dropped line, shown until the save is done (then the stored lines take over,
  // or, if it failed, the old ones come back).
  const [dropped, setDropped] = useState<{ index: number; line: SplitLine } | null>(null);
  useEffect(() => {
    if (!busy) setDropped(null);
  }, [props.lines, busy]);
  const lines = useMemo(
    () => (dropped && dropped.index < props.lines.length ? props.lines.map((l, i) => (i === dropped.index ? dropped.line : l)) : props.lines),
    [props.lines, dropped],
  );

  useEffect(() => load(imageUrl, setImg), [imageUrl]);
  // Another surface: nothing is known of it until its own mask is there (the same one saved again
  // keeps the old mask meanwhile, so the parts do not blink).
  const surface = maskUrl.split("?")[0];
  useEffect(() => setMask(null), [surface]);
  useEffect(
    () =>
      load(maskUrl, (m) => {
        const c = document.createElement("canvas");
        c.width = width;
        c.height = height;
        const ctx = c.getContext("2d", { willReadFrequently: true })!;
        ctx.drawImage(m, 0, 0, width, height);
        const rgba = ctx.getImageData(0, 0, width, height).data;
        const a = new Uint8ClampedArray(width * height);
        for (let i = 0; i < a.length; i++) a[i] = rgba[i * 4];
        setMask(a);
      }),
    [maskUrl, width, height],
  );
  useEffect(() => {
    setStart(null);
    setHover(null);
    setDrag(null);
    press.current = null;
  }, [tool]);

  // The middles of the whole surface, whatever lines it has already: a help for the hand while
  // drawing, never saved and never in the result.
  const halves = useMemo(
    () => (mask && plane && tool === "draw" ? halfLines(mask, width, height, plane.quad, plane.width_mm, plane.height_mm) : []),
    [mask, plane, tool, width, height],
  );
  const guides = useMemo(() => (mask ? halves.flatMap((l) => guideDots(l, mask, width, height)) : []), [halves, mask, width, height]);

  const map = useMemo(() => (mask ? partMap(mask, width, height, lines) : null), [mask, width, height, lines]);
  const onParts = props.onParts;
  useEffect(() => {
    if (map && onParts) onParts(map.parts);
  }, [map, onParts]);

  // The tinted parts with white borders between them, as one overlay image.
  const overlay = useMemo(() => {
    if (!map) return null;
    const data = new ImageData(width, height);
    const { index, parts } = map;
    const sel = parts.findIndex((p) => p.key === selected);
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++) {
        const i = y * width + x;
        const p = index[i];
        if (p < 0) continue;
        const border =
          lines.length > 0 &&
          ((x + 1 < width && index[i + 1] >= 0 && index[i + 1] !== p) ||
            (y + 1 < height && index[i + width] >= 0 && index[i + width] !== p));
        const o = i * 4;
        if (border) {
          data.data.set([255, 255, 255, 255], o);
        } else if (lines.length) {
          const [r, g, b] = PALETTE[p % PALETTE.length];
          data.data.set([r, g, b, p === sel ? 120 : 45], o);
        }
      }
    }
    const c = document.createElement("canvas");
    c.width = width;
    c.height = height;
    c.getContext("2d")!.putImageData(data, 0, 0);
    return c;
  }, [map, selected, width, height, lines.length]);

  useEffect(() => {
    const c = canvasRef.current;
    if (!c || !img) return;
    c.width = width;
    c.height = height;
    const ctx = c.getContext("2d")!;
    ctx.drawImage(img, 0, 0, width, height);
    if (overlay) ctx.drawImage(overlay, 0, 0);
    const scale = fitScale(width, c.getBoundingClientRect().width);
    if (map && lines.length) {
      ctx.font = `bold ${Math.round(18 * scale)}px system-ui, sans-serif`;
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      for (const p of map.parts) {
        const r = 14 * scale;
        ctx.beginPath();
        ctx.arc(p.cx, p.cy, r, 0, Math.PI * 2);
        ctx.fillStyle = p.key === selected ? "#ffcc33" : "rgba(0,0,0,0.65)";
        ctx.fill();
        ctx.fillStyle = p.key === selected ? "#1a1a1a" : "#fff";
        ctx.fillText(String(p.number), p.cx, p.cy + scale);
      }
    }
    // The half guides, under everything else: white dots, dark around them for a light tile, from
    // one end of the surface to the other (fainter where something stands in front of it).
    ctx.lineCap = "round";
    ctx.setLineDash([0.1, 7 * scale]);
    for (const { from, to, hidden } of guides) {
      const strength = hidden ? 0.5 : 1;
      for (const [style, w] of [[`rgba(0,0,0,${0.45 * strength})`, 3.6], [`rgba(255,255,255,${0.9 * strength})`, 2]] as const) {
        ctx.strokeStyle = style;
        ctx.lineWidth = w * scale;
        ctx.beginPath();
        ctx.moveTo(...from);
        ctx.lineTo(...to);
        ctx.stroke();
      }
    }
    ctx.setLineDash([]);
    ctx.lineCap = "butt";
    // The lines themselves, each with a handle at both ends (the one dragged: where it is now).
    lines.forEach((stored, i) => {
      const moving = drag && drag.index === i && drag.moved;
      const [x1, y1, x2, y2] = moving ? drag.line : stored;
      if (moving) {
        // where it will cut: the whole line, faint
        const [dx, dy] = [x2 - x1, y2 - y1];
        const k = (width + height) / Math.max(1, Math.hypot(dx, dy));
        ctx.strokeStyle = "#ffcc33";
        ctx.setLineDash([8 * scale, 6 * scale]);
        ctx.lineWidth = 1.5 * scale;
        ctx.beginPath();
        ctx.moveTo(x1 - dx * k, y1 - dy * k);
        ctx.lineTo(x1 + dx * k, y1 + dy * k);
        ctx.stroke();
        ctx.setLineDash([]);
      }
      ctx.lineCap = "round";
      ctx.strokeStyle = "rgba(0,0,0,0.55)";
      ctx.lineWidth = 4.5 * scale;
      ctx.beginPath();
      ctx.moveTo(x1, y1);
      ctx.lineTo(x2, y2);
      ctx.stroke();
      ctx.strokeStyle = moving ? "#ffcc33" : "#fff";
      ctx.lineWidth = 2 * scale;
      ctx.stroke();
      for (const [x, y] of [
        [x1, y1],
        [x2, y2],
      ]) {
        ctx.beginPath();
        ctx.arc(x, y, 7 * scale, 0, Math.PI * 2);
        ctx.fillStyle = moving ? "#ffcc33" : "#fff";
        ctx.fill();
        ctx.lineWidth = 2 * scale;
        ctx.strokeStyle = "rgba(0,0,0,0.65)";
        ctx.stroke();
      }
    });
    if (start && tool === "draw") {
      let end = hover ?? start;
      let from = start;
      if (Math.hypot(end[0] - start[0], end[1] - start[1]) >= MIN_LINE_PX) {
        const s = straighten([start[0], start[1], end[0], end[1]]);
        from = [s[0], s[1]];
        end = [s[2], s[3]];
      }
      ctx.strokeStyle = "#ffcc33";
      ctx.lineWidth = 3 * scale;
      ctx.setLineDash([]);
      ctx.beginPath();
      ctx.moveTo(...from);
      ctx.lineTo(...end);
      ctx.stroke();
      // where it will cut: the whole line, faint
      const [dx, dy] = [end[0] - from[0], end[1] - from[1]];
      const len = Math.hypot(dx, dy);
      if (len > MIN_LINE_PX) {
        const k = (width + height) / len;
        ctx.setLineDash([8 * scale, 6 * scale]);
        ctx.lineWidth = 1.5 * scale;
        ctx.beginPath();
        ctx.moveTo(from[0] - dx * k, from[1] - dy * k);
        ctx.lineTo(from[0] + dx * k, from[1] + dy * k);
        ctx.stroke();
        ctx.setLineDash([]);
      }
      for (const [x, y] of [from, end]) {
        ctx.beginPath();
        ctx.arc(x, y, 6 * scale, 0, Math.PI * 2);
        ctx.fillStyle = "#ffcc33";
        ctx.fill();
      }
    }
    // zoom.frame: the canvas's size on screen changed (zoom, resize, rotation): new line widths
  }, [img, overlay, map, lines, selected, start, hover, tool, width, height, props.snap, drag, guides, zoom.frame]);

  /** image px per screen px */
  function scale(): number {
    return fitScale(width, canvasRef.current!.getBoundingClientRect().width);
  }

  /** A line as the hand meant it: on a half guide it nearly follows, else along the surface's own
   * directions when it is close to one. */
  function straighten(line: SplitLine): SplitLine {
    const onHalf = snapToHalf(line, halves, (byTouch.current ? TOUCH_HALF_SNAP : HALF_SNAP) * scale());
    return onHalf !== line || !props.snap ? onHalf : props.snap(line);
  }

  function toImage(e: React.PointerEvent): [number, number] {
    const r = canvasRef.current!.getBoundingClientRect();
    const s = fitScale(width, r.width);
    return [Math.min(width, Math.max(0, (e.clientX - r.left) * s)), Math.min(height, Math.max(0, (e.clientY - r.top) * s))];
  }

  /** The line (and which part of it) under `p`: an end handle first, then the line where
   * it cuts the surface (its drawn piece, or its extension across the surface). */
  function hitTest(p: [number, number], touch: boolean): { index: number; grab: Grab } | null {
    const s = scale();
    const handleGrab = touch ? TOUCH_HANDLE_GRAB : HANDLE_GRAB;
    const lineGrab = touch ? TOUCH_LINE_GRAB : LINE_GRAB;
    let handle: { index: number; grab: Grab; d: number } | null = null;
    for (let index = 0; index < lines.length; index++) {
      const [x1, y1, x2, y2] = lines[index];
      for (const [grab, x, y] of [
        ["a", x1, y1],
        ["b", x2, y2],
      ] as const) {
        const d = Math.hypot(p[0] - x, p[1] - y);
        if (d <= handleGrab * s && (!handle || d < handle.d)) handle = { index, grab, d };
      }
    }
    if (handle) return handle;
    const xi = Math.min(width - 1, Math.round(p[0]));
    const yi = Math.min(height - 1, Math.round(p[1]));
    const onSurface = !!mask && mask[yi * width + xi] >= 128;
    let body: { index: number; grab: Grab; d: number } | null = null;
    for (let index = 0; index < lines.length; index++) {
      const [x1, y1, x2, y2] = lines[index];
      const [dx, dy] = [x2 - x1, y2 - y1];
      const len2 = dx * dx + dy * dy;
      if (len2 < 1) continue;
      const t = ((p[0] - x1) * dx + (p[1] - y1) * dy) / len2;
      const toLine = Math.abs(dx * (p[1] - y1) - dy * (p[0] - x1)) / Math.sqrt(len2);
      const tc = Math.min(1, Math.max(0, t));
      const toSegment = Math.hypot(p[0] - (x1 + tc * dx), p[1] - (y1 + tc * dy));
      const d = onSurface ? toLine : toSegment;
      if (d <= lineGrab * s && (!body || d < body.d)) body = { index, grab: "line", d };
    }
    return body;
  }

  /** The dragged line with the pointer at `p`: an end follows it, a whole line moves by
   * as much (kept on the photo). */
  function dragged(d: Drag, p: [number, number]): SplitLine {
    const [x1, y1, x2, y2] = d.orig;
    if (d.grab === "a") return [p[0], p[1], x2, y2];
    if (d.grab === "b") return [x1, y1, p[0], p[1]];
    let dx = p[0] - d.from[0];
    let dy = p[1] - d.from[1];
    dx = Math.min(Math.max(dx, Math.min(0, -Math.min(x1, x2))), Math.max(0, width - Math.max(x1, x2)));
    dy = Math.min(Math.max(dy, Math.min(0, -Math.min(y1, y2))), Math.max(0, height - Math.max(y1, y2)));
    return [x1 + dx, y1 + dy, x2 + dx, y2 + dy];
  }

  function tap(p: [number, number]) {
    if (tool === "pick") {
      if (!map) return;
      const i = Math.round(Math.min(height - 1, p[1])) * width + Math.round(Math.min(width - 1, p[0]));
      if (map.index[i] >= 0) props.onPick(keyAt(lines, p[0], p[1]));
      return;
    }
    if (!start) {
      if (lines.length >= MAX_LINES) return;
      setStart(p);
      setHover(p);
      return;
    }
    addLine(start, p);
    setStart(null);
    setHover(null);
  }

  /** A line from `a` to `b`, if it is long enough. */
  function addLine(a: [number, number], b: [number, number]) {
    if (Math.hypot(b[0] - a[0], b[1] - a[1]) < MIN_LINE_PX) return;
    const raw = [a[0], a[1], b[0], b[1]].map((v) => Math.round(v * 10) / 10) as SplitLine;
    props.onAddLine(straighten(raw));
  }

  /** Drop what the pointer was doing (a second finger, or the browser took the pointer):
   * nothing is saved. A line's first end set by an earlier tap stays. */
  function abandon() {
    setDrag(null);
    const pr = press.current;
    press.current = null;
    if (pr?.kind === "first") {
      setStart(null);
      setHover(null);
    } else if (pr?.kind === "second") {
      setHover(start);
    }
  }

  function onPointerDown(e: React.PointerEvent) {
    if (zoom.down(e)) {
      abandon();
      return;
    }
    if (e.button !== 0 || busy || zoom.held() || press.current || drag) return;
    const p = toImage(e);
    const touch = e.pointerType !== "mouse";
    byTouch.current = touch;
    const slop = (touch ? TOUCH_DRAG_START : DRAG_START) * scale();
    // Halfway through drawing a line, a press ends it (even on another line).
    const hit = start ? null : hitTest(p, touch);
    if (hit) {
      const orig = lines[hit.index];
      setDrag({ ...hit, id: e.pointerId, from: p, orig, line: orig, moved: false });
    } else if (tool === "pick") {
      press.current = { id: e.pointerId, kind: "pick", from: p, slop };
    } else if (start) {
      press.current = { id: e.pointerId, kind: "second", from: p, slop };
      setHover(p); // the line shows at once, and follows the finger until it lifts
    } else {
      if (lines.length >= MAX_LINES) return;
      press.current = { id: e.pointerId, kind: "first", from: p, slop };
      setStart(p);
      setHover(p);
    }
    canvasRef.current?.setPointerCapture?.(e.pointerId);
  }

  function onPointerMove(e: React.PointerEvent) {
    if (zoom.move(e)) return;
    const p = toImage(e);
    if (drag) {
      if (drag.id !== e.pointerId) return;
      if (busy) {
        // A save took over: the line stays where it was.
        setDrag(null);
        return;
      }
      const moved = drag.moved || Math.hypot(p[0] - drag.from[0], p[1] - drag.from[1]) >= DRAG_START * scale();
      if (moved) setDrag({ ...drag, moved, line: dragged(drag, p) });
      return;
    }
    const pr = press.current;
    if (pr) {
      if (pr.id === e.pointerId && pr.kind !== "pick") setHover(p);
      return;
    }
    if (start) {
      setHover(p); // a mouse: the line follows it until the second click
      return;
    }
    const c = canvasRef.current;
    if (c && e.pointerType === "mouse") {
      const hit = busy ? null : hitTest(p, false);
      c.style.cursor = hit ? (hit.grab === "line" ? "move" : "grab") : "";
    }
  }

  function onPointerUp(e: React.PointerEvent) {
    if (zoom.up(e)) return; // a finger of a pinch: what it was doing was dropped
    const pr = press.current;
    if (pr && pr.id === e.pointerId) {
      press.current = null;
      const p = toImage(e);
      if (pr.kind === "pick") {
        if (Math.hypot(p[0] - pr.from[0], p[1] - pr.from[1]) <= pr.slop) tap(pr.from);
        return;
      }
      if (pr.kind === "first" && Math.hypot(p[0] - pr.from[0], p[1] - pr.from[1]) <= Math.max(pr.slop, MIN_LINE_PX)) {
        setHover(pr.from); // a tap: the line's first end; the second tap (or a press-drag) ends it
        return;
      }
      // released after a drag (press, drag, release), or the second tap: the line ends here
      addLine(pr.kind === "first" ? pr.from : (start ?? pr.from), p);
      setStart(null);
      setHover(null);
      return;
    }
    const d = drag;
    if (!d || d.id !== e.pointerId) return;
    setDrag(null);
    if (busy) {
      // A save took over while the line was being dragged: the line keeps the
      // place it had (the server has the old one).
      setDropped(null);
      return;
    }
    if (!d.moved) {
      tap(d.from); // a tap on a line: what a tap does anywhere
      return;
    }
    const current = props.lines[d.index];
    // the lines changed under the drag (an undo): drop it
    if (!current || current.some((v, k) => v !== d.orig[k])) return;
    let line = dragged(d, toImage(e));
    if (Math.hypot(line[2] - line[0], line[3] - line[1]) < MIN_LINE_PX) return; // both ends on one point
    line = straighten(line);
    line = keepSense(d.orig, line.map((v) => Math.round(v * 10) / 10) as SplitLine);
    if (line.every((v, k) => v === d.orig[k])) return;
    setDropped({ index: d.index, line });
    props.onMoveLine(d.index, line);
  }

  function onPointerCancel(e: React.PointerEvent) {
    zoom.up(e);
    if (press.current?.id === e.pointerId || drag?.id === e.pointerId) abandon();
  }

  return (
    <ZoomBox zoom={zoom} className=" split-viewport">
      <canvas
        ref={canvasRef}
        width={width}
        height={height}
        className={"editor-canvas split-canvas" + (tool === "pick" ? " picking" : "") + (drag?.moved ? " dragging" : "")}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerCancel}
        onContextMenu={(e) => e.preventDefault()}
      />
    </ZoomBox>
  );
}

function load(src: string, set: (i: HTMLImageElement) => void) {
  const i = new Image();
  let alive = true;
  i.onload = () => alive && set(i);
  i.src = src;
  return () => {
    alive = false;
  };
}
