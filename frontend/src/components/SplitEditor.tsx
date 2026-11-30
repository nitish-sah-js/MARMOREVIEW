import { useEffect, useMemo, useRef, useState } from "react";
import { keepSense, keyAt, MAX_LINES, partMap, type PartInfo, type SplitLine } from "../lib/partition";
import { fitScale } from "../lib/scale";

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
// grab distances in screen px (converted to image px by the canvas's scale)
const HANDLE_GRAB = 18;
const LINE_GRAB = 12;
const DRAG_START = 4;

type Grab = "a" | "b" | "line";
interface Drag {
  index: number;
  grab: Grab;
  from: [number, number]; // where the pointer went down (image px)
  orig: SplitLine;
  line: SplitLine; // where it is now
  moved: boolean;
}

/** The room with one surface split into parts: each part tinted and numbered, the split
 * lines drawn with a handle at each end. Draw: tap two points for a line (it cuts the
 * whole surface). Pick: tap a part. In both, drag a handle to move that end or a line to
 * move it whole. */
export function SplitEditor(props: Props) {
  const { imageUrl, maskUrl, width, height, selected, tool, busy = false } = props;
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const [img, setImg] = useState<HTMLImageElement | null>(null);
  const [mask, setMask] = useState<Uint8ClampedArray | null>(null);
  const [start, setStart] = useState<[number, number] | null>(null);
  const [hover, setHover] = useState<[number, number] | null>(null);
  const [drag, setDrag] = useState<Drag | null>(null);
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
    setDrag(null);
  }, [tool]);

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
      if (props.snap && Math.hypot(end[0] - start[0], end[1] - start[1]) >= MIN_LINE_PX) {
        const s = props.snap([start[0], start[1], end[0], end[1]]);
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
  }, [img, overlay, map, lines, selected, start, hover, tool, width, height, props.snap, drag]);

  /** image px per screen px */
  function scale(): number {
    return fitScale(width, canvasRef.current!.getBoundingClientRect().width);
  }

  function toImage(e: React.PointerEvent): [number, number] {
    const r = canvasRef.current!.getBoundingClientRect();
    const s = fitScale(width, r.width);
    return [Math.min(width, Math.max(0, (e.clientX - r.left) * s)), Math.min(height, Math.max(0, (e.clientY - r.top) * s))];
  }

  /** The line (and which part of it) under `p`: an end handle first, then the line where
   * it cuts the surface (its drawn piece, or its extension across the surface). */
  function hitTest(p: [number, number]): { index: number; grab: Grab } | null {
    const s = scale();
    let handle: { index: number; grab: Grab; d: number } | null = null;
    for (let index = 0; index < lines.length; index++) {
      const [x1, y1, x2, y2] = lines[index];
      for (const [grab, x, y] of [
        ["a", x1, y1],
        ["b", x2, y2],
      ] as const) {
        const d = Math.hypot(p[0] - x, p[1] - y);
        if (d <= HANDLE_GRAB * s && (!handle || d < handle.d)) handle = { index, grab, d };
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
      if (d <= LINE_GRAB * s && (!body || d < body.d)) body = { index, grab: "line", d };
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
    if (Math.hypot(p[0] - start[0], p[1] - start[1]) >= MIN_LINE_PX) {
      const raw = [start[0], start[1], p[0], p[1]].map((v) => Math.round(v * 10) / 10) as SplitLine;
      props.onAddLine(props.snap ? props.snap(raw) : raw);
    }
    setStart(null);
    setHover(null);
  }

  function onPointerDown(e: React.PointerEvent) {
    if (e.button !== 0 || busy) return;
    const p = toImage(e);
    // Halfway through drawing a line, a tap ends it (even on another line).
    const hit = start ? null : hitTest(p);
    if (hit) {
      const orig = lines[hit.index];
      setDrag({ ...hit, from: p, orig, line: orig, moved: false });
      canvasRef.current?.setPointerCapture?.(e.pointerId);
      return;
    }
    tap(p);
  }

  function onPointerMove(e: React.PointerEvent) {
    const p = toImage(e);
    if (drag) {
      if (busy) {
        // A save took over: the line stays where it was.
        setDrag(null);
        return;
      }
      const moved = drag.moved || Math.hypot(p[0] - drag.from[0], p[1] - drag.from[1]) >= DRAG_START * scale();
      if (moved) setDrag({ ...drag, moved, line: dragged(drag, p) });
      return;
    }
    if (start) {
      setHover(p);
      return;
    }
    const c = canvasRef.current;
    if (c && e.pointerType === "mouse") {
      const hit = busy ? null : hitTest(p);
      c.style.cursor = hit ? (hit.grab === "line" ? "move" : "grab") : "";
    }
  }

  function onPointerUp(e: React.PointerEvent) {
    const d = drag;
    if (!d) return;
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
    if (props.snap) line = props.snap(line);
    line = keepSense(d.orig, line.map((v) => Math.round(v * 10) / 10) as SplitLine);
    if (line.every((v, k) => v === d.orig[k])) return;
    setDropped({ index: d.index, line });
    props.onMoveLine(d.index, line);
  }

  return (
    <canvas
      ref={canvasRef}
      className={"editor-canvas split-canvas" + (tool === "pick" ? " picking" : "") + (drag?.moved ? " dragging" : "")}
      onPointerDown={onPointerDown}
      onPointerMove={onPointerMove}
      onPointerUp={onPointerUp}
      onPointerCancel={() => setDrag(null)}
      onContextMenu={(e) => e.preventDefault()}
    />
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
