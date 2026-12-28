/**
 * The logic of the Visualize page: its requests, the state they feed, and what a click does.
 * The page itself (`pages/Visualize.tsx`) only renders what this hands it.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type Layout, type Marble, type Pt, type Room, type Scan, type Segmentation, type Kind } from "../api";
import { type ClickPoint, type EditTool, type LoopShape, type TileGrid } from "../components/CanvasEditor";
import { pushState, redoState, undoState, type Stacks } from "../lib/editHistory";
import { planeDistance, rectangleAspect } from "../lib/homography";
import { prepareRoomUpload } from "../lib/roomUpload";
import { isTyping, undoRedoKey } from "../lib/keys";
import { parseDecimal } from "../lib/scale";

interface Measure {
  line: [Pt, Pt];
  lengthMm: number | null; // null until the user types the real length
}

/** One state of the selection; Undo steps back through them, Redo forward again. */
interface Entry {
  seg: Segmentation;
  /** the clicks that made it (a click selection), else [] */
  points: ClickPoint[];
}

const DOT_KEY = "mv.dotScale";
export const DOT_MIN = 0.3;
export const DOT_MAX = 1.5;

/** The dot size the viewer picked last time (per browser), else 1. */
function savedDotScale(): number {
  try {
    const v = Number(localStorage.getItem(DOT_KEY));
    return v >= DOT_MIN && v <= DOT_MAX ? v : 1;
  } catch {
    return 1;
  }
}

export const TOOLS: { id: EditTool; label: string; title: string }[] = [
  { id: "add", label: "Add", title: "Circle a part that is missing" },
  { id: "cut", label: "Cut", title: "Circle furniture or anything that is not the surface" },
  { id: "edge", label: "Edge", title: "Draw a straight line along an edge to make it clean and straight" },
  { id: "redraw", label: "Redraw", title: "Circle the whole surface" },
  { id: "click", label: "Click", title: "Select the surface by tapping or clicking it" },
  { id: "corners", label: "Corners", title: "Drag the yellow corners to line the tile grid up" },
];

export const SHAPE_HINTS: Record<LoopShape, string> = {
  freehand: "",
  points: "Tap the corners of the area one by one; the points join into lines. Tap the first point (or Finish shape) to close it.",
};

export const TOOL_HINTS: Record<EditTool, string> = {
  add: "Draw a loop around a part that is missing (a corner, a strip along the wall, the floor between chair legs).",
  cut: "Draw a loop around furniture, a rug or anything else that should not be tiled.",
  edge: "Press and drag a straight line exactly along an edge (where the wall meets the ceiling, a skirting, a counter's end). Next to the line the tile stops exactly on it: what spills over is trimmed and small gaps up to it are filled.",
  redraw: "Draw a loop around the whole surface.",
  click: "Tap the surface to select it (this starts a new selection). To leave out furniture or a rug, switch to Exclude and tap it (with a mouse: right-click or Shift+click).",
  corners: "Drag a yellow corner until the white lines run parallel to real lines (old joints, the wall's base). On a touch screen only this tool moves the corners.",
};

/** What becomes of a loop with "Snap to edges" on; off, the shape is used exactly as drawn. */
export const SNAP_HINTS: Partial<Record<EditTool, string>> = {
  add: "The part that looks like the surface is added, snapped to its edges.",
  cut: "It is cut out along its edges.",
  redraw: "Draw it roughly, just outside the edges: the selection snaps to the real edges inside the loop.",
};

/** Said when an edit is asked for while the last one is still being made. */
export const STILL_WORKING = "Still working on your last change: try again when it is done.";

export interface Props {
  marbles: Marble[];
  /** Fix mode: edit this already-uploaded room and save the surface into its scan. */
  room?: Room;
  kind?: Kind;
  /** id of the scan surface this selection replaces */
  replaces?: string;
  /** the surface replaced is a face of a clad object: "tile every side" starts ticked */
  cladInitially?: boolean;
  onDone?: (scan: Scan) => void;
}

export function useVisualize(props: Props) {
  const { marbles, room: givenRoom, kind, replaces, cladInitially = false, onDone } = props;
  const fixMode = !!givenRoom;
  const [room, setRoom] = useState<Room | null>(givenRoom ?? null);
  const [surface, setSurface] = useState<Kind>(kind ?? "floor");
  const [tool, setTool] = useState<EditTool>(fixMode ? (replaces ? "add" : "redraw") : "click");
  const [stacks, setStacks] = useState<Stacks<Entry>>({ past: [], future: [] });
  const history = stacks.past;
  // Fix mode with a surface to replace: its scanned outline, where editing starts.
  const [start, setStart] = useState<Entry | null>(null);
  const current = history.length ? history[history.length - 1] : null;
  const seg = current?.seg ?? null;
  const points = current?.points ?? [];
  const editing = useRef(false); // one selection request at a time: each edits the last result
  // The same, for the screen: the canvas takes no strokes while it is set (they would be lost).
  const [locked, setLocked] = useState(false);
  function lock(on: boolean) {
    editing.current = on;
    setLocked(on);
  }
  const [exclude, setExclude] = useState(false); // the Click tool marks what to leave out
  const [shape, setShape] = useState<LoopShape>("points");
  const [snap, setSnap] = useState(false); // false: shapes are used exactly as drawn
  const [clad, setClad] = useState(cladInitially); // the selection is an object: one surface per face
  const [draft, setDraft] = useState<Pt[]>([]); // the points shape being drawn
  const [dotScale, setDotScale] = useState(savedDotScale); // size of the editor's dots
  const [quad, setQuad] = useState<Pt[] | null>(null);
  const [quadEdited, setQuadEdited] = useState(false);
  const [refWidthM, setRefWidthM] = useState(3);
  // The width field while it is being typed in: any text ("", "0.", "1,5"), so it can be
  // cleared and retyped. A number in it is used at once; leaving the field shows the width
  // in use again.
  const [widthText, setWidthText] = useState<string | null>(null);
  // The customer typed the width or measured a line: their word about the room's size
  // (it sets the whole room's scale at the save). False: the field holds the room's own
  // estimate, rounded - sent back, it must not count as a measurement.
  const [widthSet, setWidthSet] = useState(false);
  const [marbleId, setMarbleId] = useState<string | null>(null);
  const [layout, setLayout] = useState<Layout>("straight");
  const [groutMm, setGroutMm] = useState(2);
  const [groutColor, setGroutColor] = useState("#d8d4cc");
  const [rotation, setRotation] = useState(0);
  const [result, setResult] = useState<string | null>(null);
  const [view, setView] = useState<"edit" | "result">("edit");
  const [measuring, setMeasuring] = useState(false);
  const [measure, setMeasure] = useState<Measure | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const renderSeq = useRef(0);
  // Jump to the result after the first render and after look changes, but not
  // while the user is fixing perspective or scale in the editor.
  const showResultNext = useRef(true);
  useEffect(() => {
    showResultNext.current = true;
  }, [marbleId, layout, groutMm, groutColor, rotation]);

  async function onRoomFile(file: File | undefined) {
    if (!file) return;
    setBusy("Uploading photo…");
    setError(null);
    try {
      const { form } = await prepareRoomUpload(file);
      const r = await api.createRoom(form);
      setRoom(r);
      resetSelection();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  async function saveSurface() {
    if (!room || !seg || !quad || !onDone) return;
    if (editing.current) {
      setError(STILL_WORKING);
      return;
    }
    lock(true);
    setBusy("Saving…");
    setError(null);
    try {
      const widthMm = refWidthM * 1000;
      const scan = await api.addSurface(room.id, {
        kind: surface,
        mask_id: seg.mask_id,
        quad,
        quad_width_mm: widthMm,
        quad_height_mm: quadEdited ? undefined : seg.quad_height_mm * (widthMm / seg.quad_width_mm),
        replaces,
        ...(clad && surface === "wall" ? { clad: true } : {}),
        ...(widthSet ? { width_set: true } : {}),
      });
      onDone(scan);
    } catch (e) {
      setError((e as Error).message);
      setBusy(null);
      lock(false);
    }
  }

  function resetSelection() {
    setStacks({ past: [], future: [] });
    setQuad(null);
    setResult(null);
    setView("edit");
    showResultNext.current = true;
    setMeasure(null);
    setMeasuring(false);
  }

  // Real size of the rectangle shown by a quad. The auto quad knows its depth;
  // an edited (or currently dragged) one gets it from its perspective.
  const planeSize = useCallback(
    (q: Pt[], dragging: boolean): [number, number] => {
      const w = refWidthM * 1000;
      if (!seg || !room) return [w, w];
      if (!quadEdited && !dragging) return [w, seg.quad_height_mm * (w / seg.quad_width_mm)];
      return [w, w / rectangleAspect(q, seg.focal_px, room.width, room.height)];
    },
    [seg, room, refWidthM, quadEdited],
  );

  // A measured reference line on the surface sets the scale.
  useEffect(() => {
    if (!quad || !measure?.lengthMm) return;
    const [w, h] = planeSize(quad, false);
    const measured = planeDistance(quad, w, h, ...measure.line);
    if (!(measured > 0) || !isFinite(measured)) return;
    const next = Math.round((w * measure.lengthMm) / measured) / 1000;
    if (next >= 0.05 && next <= 200) {
      setRefWidthM(next);
      setWidthSet(true);
      setWidthText(null);
    }
  }, [measure, quad, planeSize]);

  const marble = marbles.find((m) => m.id === marbleId);
  const grid = useMemo<TileGrid>(
    () => ({
      tileW: marble?.width_mm ?? 500,
      tileH: marble?.height_mm ?? 500,
      layout: marble ? layout : "straight",
      rotationDeg: rotation,
    }),
    [marble, layout, rotation],
  );

  // Take over a selection's plane: its quad and (rounded) width. A scanned surface keeps
  // its width to the cm, so an unchanged surface saves with its own scale.
  function adoptGeometry(s: Segmentation, exact = false) {
    setQuad(s.quad);
    setQuadEdited(false);
    setRefWidthM(exact ? Math.round(s.quad_width_mm / 10) / 100 : Math.round(s.quad_width_mm / 100) / 10);
    setWidthText(null);
    setWidthSet(false); // the room's own estimate again
    setMeasure(null);
  }

  /** A new selection state. Add / cut keep the plane (and any corner edits): the surface is the same. */
  function pushSelection(s: Segmentation, pts: ClickPoint[], keepPlane: boolean) {
    const prev = current?.seg;
    const next =
      keepPlane && prev
        ? { ...s, quad: prev.quad, quad_width_mm: prev.quad_width_mm, quad_height_mm: prev.quad_height_mm,
            geometry_source: prev.geometry_source, focal_px: prev.focal_px }
        : s;
    setStacks((h) => pushState(h, { seg: next, points: pts }));
    if (!(keepPlane && prev)) adoptGeometry(next);
  }

  // Fix mode: start from the scan's own outline of the surface being fixed.
  useEffect(() => {
    if (!givenRoom || !replaces) return;
    let alive = true;
    lock(true);
    setBusy("Loading the surface…");
    api
      .surfaceSelection(givenRoom.id, replaces)
      .then((s) => {
        if (!alive) return;
        const e = { seg: s, points: [] };
        setStart(e);
        setStacks({ past: [e], future: [] });
        adoptGeometry(s, true);
      })
      .catch((e) => {
        if (!alive) return;
        setError(`Could not load the surface (${(e as Error).message}). Draw a loop around it with Redraw.`);
        setTool("redraw");
      })
      .finally(() => {
        editing.current = false;
        if (alive) {
          setLocked(false);
          setBusy(null);
        }
      });
    return () => {
      alive = false;
    };
  }, [givenRoom, replaces]);

  async function runSegment(next: ClickPoint[], surf: Kind = surface) {
    if (!room || !next.some((p) => p.label === 1)) return;
    if (editing.current) {
      setError(STILL_WORKING);
      return;
    }
    lock(true);
    setBusy("Finding the surface…");
    setError(null);
    try {
      const s = await api.segment(
        room.id,
        next.map((p) => [Math.round(p.x), Math.round(p.y)] as Pt),
        next.map((p) => p.label),
        surf,
      );
      pushSelection(s, next, false);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      lock(false);
      setBusy(null);
    }
  }

  function addPoint(p: ClickPoint) {
    // Clicks extend a click selection; on any other selection they start a new one.
    const next = [...points, p];
    if (!next.some((q) => q.label === 1)) {
      setError("Select the surface first (Include, tap it); then Exclude marks what to leave out.");
      return;
    }
    runSegment(next);
  }

  async function runEdge([[x1, y1], [x2, y2]]: [Pt, Pt]) {
    if (!room) return;
    if (editing.current) {
      setError(STILL_WORKING);
      return;
    }
    if (!seg) {
      setError("There is no selection yet: draw a loop around the whole surface with Redraw.");
      return;
    }
    lock(true);
    setBusy("Straightening the edge…");
    setError(null);
    try {
      const r1 = (v: number) => Math.round(v * 10) / 10;
      const s = await api.segmentEdge(room.id, {
        line: [r1(x1), r1(y1), r1(x2), r1(y2)],
        base_mask_id: seg.mask_id,
        surface,
      });
      pushSelection(s, [], true); // the same surface: keep its corners and size
    } catch (e) {
      setError((e as Error).message);
    } finally {
      lock(false);
      setBusy(null);
    }
  }

  async function runLoop(polygon: Pt[]) {
    if (!room || tool === "click" || tool === "edge" || tool === "corners") return;
    if (editing.current) {
      setError(STILL_WORKING);
      return;
    }
    const mode = tool;
    if (mode !== "redraw" && !seg) {
      setError("There is no selection yet: draw a loop around the whole surface with Redraw.");
      return;
    }
    lock(true);
    setBusy(!snap ? "Using your shape…" : mode === "cut" ? "Cutting along the edges…" : "Fitting to the edges…");
    setError(null);
    try {
      const s = await api.segmentLoop(room.id, {
        polygon: polygon.map(([x, y]) => [Math.round(x * 10) / 10, Math.round(y * 10) / 10] as Pt),
        mode,
        base_mask_id: seg?.mask_id,
        surface,
        snap,
      });
      pushSelection(s, [], mode !== "redraw");
      setDraft([]);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      lock(false);
      setBusy(null);
    }
  }

  function finishDraft() {
    if (draft.length < 3) return;
    runLoop(draft);
  }

  // Keyboard for the points shape: Enter closes it, Backspace removes the last point, Escape drops it.
  useEffect(() => {
    if (!draft.length) return;
    const onKey = (e: KeyboardEvent) => {
      if (isTyping(e.target)) return;
      if (e.key === "Enter") finishDraft();
      else if (e.key === "Backspace") setDraft((d) => d.slice(0, -1));
      else if (e.key === "Escape") setDraft([]);
      else return;
      e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const loopTool = tool !== "click" && tool !== "edge" && tool !== "corners"; // the tools that draw a loop (shape, snap)
  const canUndo = history.length > (start ? 1 : 0);
  function undo() {
    if (!canUndo) return;
    const undone = undoState(stacks);
    const next = undone.past;
    if (!next.length) {
      resetSelection();
      setStacks(undone); // the reset empties the stacks; the undone entry stays redoable
      return;
    }
    const prev = next[next.length - 1].seg;
    setStacks(undone);
    if (current && prev.quad !== current.seg.quad && !quadEdited) adoptGeometry(prev, next.length === 1 && !!start);
  }

  const canRedo = stacks.future.length > 0;
  function redo() {
    const entry = stacks.future[stacks.future.length - 1];
    if (!entry) return;
    setStacks(redoState(stacks));
    // the same rule as undo: a step that changed the plane brings its plane back
    if ((!current || entry.seg.quad !== current.seg.quad) && !quadEdited) adoptGeometry(entry.seg);
  }

  // Ctrl+Z undoes a selection step, Ctrl+Y (or Ctrl+Shift+Z) redoes it.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const what = undoRedoKey(e);
      if (!what || busy || draft.length) return;
      if (what === "undo") undo();
      else redo();
      e.preventDefault();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  function changeDotScale(v: number) {
    setDotScale(v);
    try {
      localStorage.setItem(DOT_KEY, String(v));
    } catch {
      /* private window: the size is just not remembered */
    }
  }

  function clearSelection() {
    if (!start) {
      resetSelection();
      return;
    }
    setStacks({ past: [start], future: [] });
    adoptGeometry(start.seg, true);
  }

  /** The width field typed in: a positive number in it is the customer's width at once. */
  function typeWidth(text: string) {
    setWidthText(text);
    const v = parseDecimal(text);
    if (v === null || !(v > 0)) return;
    setMeasure(null); // a typed width overrides the measured one
    setRefWidthM(v);
    setWidthSet(true);
  }

  /** Leaving the width field (or Enter): it shows the width in use (an empty or unfinished
   *  entry falls back to it). */
  function settleWidth() {
    setWidthText(null);
  }

  function changeSurface(s: Kind) {
    setSurface(s);
    if (points.length) runSegment(points, s);
  }

  // Re-render whenever anything that affects the output changes.
  useEffect(() => {
    if (!room || !seg || !quad || !marbleId) return;
    const seq = ++renderSeq.current;
    const t = setTimeout(async () => {
      setBusy("Rendering…");
      setError(null);
      try {
        const widthMm = refWidthM * 1000;
        const r = await api.render({
          room_id: room.id,
          mask_id: seg.mask_id,
          marble_id: marbleId,
          quad,
          quad_width_mm: widthMm,
          // The auto quad knows its real depth; after manual edits the backend derives it.
          quad_height_mm: quadEdited ? undefined : seg.quad_height_mm * (widthMm / seg.quad_width_mm),
          layout,
          grout_mm: groutMm,
          grout_color: groutColor,
          rotation_deg: rotation,
          // a countertop drawn by hand gets its slab's face (the front edge)
          surface,
          width_set: widthSet,
        });
        if (seq === renderSeq.current) {
          setResult(r.image_url);
          if (showResultNext.current) setView("result");
          showResultNext.current = false;
        }
      } catch (e) {
        if (seq === renderSeq.current) setError((e as Error).message);
      } finally {
        if (seq === renderSeq.current) setBusy(null);
      }
    }, 250);
    return () => clearTimeout(t);
  }, [room, seg, quad, quadEdited, marbleId, refWidthM, widthSet, layout, groutMm, groutColor, rotation]);

  return {
    addPoint,
    busy,
    canRedo,
    canUndo,
    changeDotScale,
    changeSurface,
    clad,
    clearSelection,
    dotScale,
    draft,
    error,
    exclude,
    finishDraft,
    fixMode,
    grid,
    groutColor,
    groutMm,
    layout,
    locked,
    loopTool,
    marbleId,
    measure,
    measuring,
    onRoomFile,
    planeSize,
    points,
    quad,
    quadEdited,
    redo,
    refWidthM,
    result,
    room,
    rotation,
    runEdge,
    runLoop,
    saveSurface,
    seg,
    setClad,
    setDraft,
    setExclude,
    setGroutColor,
    setGroutMm,
    setLayout,
    setMarbleId,
    setMeasure,
    setMeasuring,
    setQuad,
    setQuadEdited,
    setRefWidthM,
    setRotation,
    setShape,
    setSnap,
    setTool,
    setView,
    settleWidth,
    shape,
    snap,
    start,
    surface,
    tool,
    typeWidth,
    undo,
    view,
    widthField: widthText ?? String(refWidthM),
    widthSet,
  };
}
