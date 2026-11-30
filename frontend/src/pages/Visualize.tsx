import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type Layout, type Marble, type Pt, type Room, type Scan, type Segmentation, type Surface } from "../api";
import { BeforeAfter } from "../components/BeforeAfter";
import { CanvasEditor, type ClickPoint, type EditTool, type LoopShape, type TileGrid } from "../components/CanvasEditor";
import { pushState, redoState, undoState, type Stacks } from "../lib/editHistory";
import { planeDistance, rectangleAspect } from "../lib/homography";
import { prepareRoomUpload } from "../lib/roomUpload";
import { isTyping, undoRedoKey } from "../lib/keys";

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
const DOT_MIN = 0.3;
const DOT_MAX = 1.5;

/** The dot size the viewer picked last time (per browser), else 1. */
function savedDotScale(): number {
  try {
    const v = Number(localStorage.getItem(DOT_KEY));
    return v >= DOT_MIN && v <= DOT_MAX ? v : 1;
  } catch {
    return 1;
  }
}

const TOOLS: { id: EditTool; label: string; title: string }[] = [
  { id: "add", label: "Add", title: "Circle a part that is missing" },
  { id: "cut", label: "Cut", title: "Circle furniture or anything that is not the surface" },
  { id: "edge", label: "Edge", title: "Draw a straight line along an edge to make it clean and straight" },
  { id: "redraw", label: "Redraw", title: "Circle the whole surface" },
  { id: "click", label: "Click", title: "Select the surface by clicking" },
];

const SHAPE_HINTS: Record<LoopShape, string> = {
  freehand: "",
  points: "Tap the corners of the area one by one; the points join into lines. Tap the first point (or Finish shape) to close it.",
};

const TOOL_HINTS: Record<EditTool, string> = {
  add: "Draw a loop around a part that is missing (a corner, a strip along the wall, the floor between chair legs). The part that looks like the surface is added, snapped to its edges.",
  cut: "Draw a loop around furniture, a rug or anything else that should not be tiled. It is cut out along its edges.",
  edge: "Press and drag a straight line exactly along an edge (where the wall meets the ceiling, a skirting, a counter's end). Next to the line the tile stops exactly on it: what spills over is trimmed and small gaps up to it are filled.",
  redraw: "Draw a rough loop around the whole surface, just outside its edges. The selection snaps to the real edges inside the loop.",
  click: "Click the surface to select it (this starts a new selection). Right-click (or Shift+click) to exclude furniture or rugs.",
};

interface Props {
  marbles: Marble[];
  /** Fix mode: edit this already-uploaded room and save the surface into its scan. */
  room?: Room;
  kind?: Surface;
  /** id of the scan surface this selection replaces */
  replaces?: string;
  /** the surface replaced is a face of a clad object: "tile every side" starts ticked */
  cladInitially?: boolean;
  onDone?: (scan: Scan) => void;
}

/** Customer side: upload a room, tap the surface, pick a marble, see it installed. */
export function Visualize({ marbles, room: givenRoom, kind, replaces, cladInitially = false, onDone }: Props) {
  const fixMode = !!givenRoom;
  const [room, setRoom] = useState<Room | null>(givenRoom ?? null);
  const [surface, setSurface] = useState<Surface>(kind ?? "floor");
  const [tool, setTool] = useState<EditTool>(fixMode ? (replaces ? "add" : "redraw") : "click");
  const [stacks, setStacks] = useState<Stacks<Entry>>({ past: [], future: [] });
  const history = stacks.past;
  // Fix mode with a surface to replace: its scanned outline, where editing starts.
  const [start, setStart] = useState<Entry | null>(null);
  const current = history.length ? history[history.length - 1] : null;
  const seg = current?.seg ?? null;
  const points = current?.points ?? [];
  const editing = useRef(false); // one selection request at a time: each edits the last result
  const [shape, setShape] = useState<LoopShape>("freehand");
  const [snap, setSnap] = useState(true); // false: shapes are used exactly as drawn
  const [clad, setClad] = useState(cladInitially); // the selection is an object: one surface per face
  const [draft, setDraft] = useState<Pt[]>([]); // the points shape being drawn
  const [dotScale, setDotScale] = useState(savedDotScale); // size of the editor's dots
  const [quad, setQuad] = useState<Pt[] | null>(null);
  const [quadEdited, setQuadEdited] = useState(false);
  const [refWidthM, setRefWidthM] = useState(3);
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
    editing.current = true;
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
        if (alive) setBusy(null);
      });
    return () => {
      alive = false;
    };
  }, [givenRoom, replaces]);

  async function runSegment(next: ClickPoint[], surf: Surface = surface) {
    if (!room || !next.some((p) => p.label === 1) || editing.current) return;
    editing.current = true;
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
      editing.current = false;
      setBusy(null);
    }
  }

  function addPoint(p: ClickPoint) {
    // Clicks extend a click selection; on any other selection they start a new one.
    const next = [...points, p];
    if (!next.some((q) => q.label === 1)) {
      setError("Click on the surface first; right-click marks what to leave out.");
      return;
    }
    runSegment(next);
  }

  async function runEdge([[x1, y1], [x2, y2]]: [Pt, Pt]) {
    if (!room || editing.current) return;
    if (!seg) {
      setError("There is no selection yet: draw a loop around the whole surface with Redraw.");
      return;
    }
    editing.current = true;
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
      editing.current = false;
      setBusy(null);
    }
  }

  async function runLoop(polygon: Pt[]) {
    if (!room || tool === "click" || tool === "edge" || editing.current) return;
    const mode = tool;
    if (mode !== "redraw" && !seg) {
      setError("There is no selection yet: draw a loop around the whole surface with Redraw.");
      return;
    }
    editing.current = true;
    setBusy(mode === "cut" ? "Cutting along the edges…" : "Fitting to the edges…");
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
      editing.current = false;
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

  const loopTool = tool !== "click" && tool !== "edge"; // the tools that draw a loop (shape, snap)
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

  function changeSurface(s: Surface) {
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

  return (
    <div className="visualize">
      <section className="stage panel">
        {!room ? (
          <label className="drop big">
            <span>
              <strong>Upload a photo of your room</strong>
              <br />
              Take it standing, phone held level, with the floor or wall clearly visible.
            </span>
            <input type="file" accept="image/*" onChange={(e) => onRoomFile(e.target.files?.[0])} />
          </label>
        ) : (
          <>
            <div className="stage-bar">
              {!fixMode && (
                <div className="tabs">
                  <button className={view === "edit" ? "active" : ""} onClick={() => setView("edit")}>
                    Select area
                  </button>
                  <button className={view === "result" ? "active" : ""} disabled={!result} onClick={() => setView("result")}>
                    Result
                  </button>
                </div>
              )}
              {busy && <span className="busy">{busy}</span>}
              <div className="spacer" />
              {result && (
                <a className="ghost small button" href={result} download="marble-room.jpg">
                  Download
                </a>
              )}
              {!fixMode && (
                <label className="ghost small button">
                  New photo
                  <input type="file" accept="image/*" hidden onChange={(e) => onRoomFile(e.target.files?.[0])} />
                </label>
              )}
            </div>
            {view === "result" && result ? (
              <BeforeAfter before={room.image_url} after={result} />
            ) : (
              <CanvasEditor
                imageUrl={room.image_url}
                width={room.width}
                height={room.height}
                overlay={seg?.overlay ?? null}
                points={points}
                quad={quad}
                planeSize={planeSize}
                grid={seg ? grid : null}
                measuring={measuring}
                measure={measure?.line ?? null}
                tool={tool}
                shape={shape}
                draft={draft}
                onDraftPoint={(p) => setDraft((d) => [...d, p])}
                onDraftClose={finishDraft}
                onAddPoint={addPoint}
                onLoop={runLoop}
                onEdge={runEdge}
                dotScale={dotScale}
                onQuadChange={(q) => {
                  setQuad(q);
                  setQuadEdited(true);
                }}
                onMeasure={(line) => {
                  setMeasure({ line, lengthMm: null });
                  setMeasuring(false);
                }}
              />
            )}
            <p className="hint">
              {view !== "edit"
                ? "Drag the slider to compare. Switch to “Select area” to adjust."
                : measuring
                  ? "Drag a line along something on the surface whose real length you know (a tile edge, a door width)."
                  : [
                      TOOL_HINTS[tool],
                      loopTool ? SHAPE_HINTS[shape] : "",
                      loopTool && !snap ? "Snap to edges is off: the shape is used exactly as you draw it." : "",
                      layout === "continuous"
                        ? "A continuous slab has no joints: the faint lines show where the pattern repeats. Drag the yellow corners until they run parallel to real lines."
                        : "The white lines show where the tile joints will go: drag the yellow corners until they run parallel to real lines (old joints, wall base).",
                    ].filter(Boolean).join(" ")}
            </p>
            {error && <p className="error">{error}</p>}
          </>
        )}
      </section>

      <aside className="controls panel">
        <h2>{fixMode ? "Select the surface" : "1. Surface"}</h2>
        <div className="seg-buttons">
          {(["floor", "wall", "countertop"] as Surface[]).map((s) => (
            <button key={s} className={surface === s ? "active" : ""} disabled={fixMode && surface !== s} onClick={() => changeSurface(s)}>
              {s}
            </button>
          ))}
        </div>
        <div className="tool-buttons" role="group" aria-label="Selection tool">
          {TOOLS.map((t) => (
            <button
              key={t.id}
              className={"small" + (tool === t.id ? " active" : "")}
              aria-pressed={tool === t.id}
              disabled={(t.id === "add" || t.id === "cut" || t.id === "edge") && !seg}
              title={t.title}
              onClick={() => {
                setTool(t.id);
                setMeasuring(false);
                setDraft([]);
              }}
            >
              {t.label}
            </button>
          ))}
        </div>
        {loopTool && (
          <div className="shape-options">
            <div className="shape-buttons" role="group" aria-label="Shape">
              {(["freehand", "points"] as LoopShape[]).map((s) => (
                <button
                  key={s}
                  className={"small" + (shape === s ? " active" : "")}
                  aria-pressed={shape === s}
                  onClick={() => {
                    setShape(s);
                    setDraft([]);
                  }}
                >
                  {s === "freehand" ? "Circle" : "Points"}
                </button>
              ))}
            </div>
            <label className="check snap">
              <input type="checkbox" checked={snap} onChange={(e) => setSnap(e.target.checked)} />
              Snap to edges
            </label>
          </div>
        )}
        {loopTool && shape === "points" && draft.length > 0 && (
          <div className="row">
            <button className="small" disabled={draft.length < 3 || !!busy} onClick={finishDraft}>
              Finish shape
            </button>
            <button className="ghost small" onClick={() => setDraft((d) => d.slice(0, -1))}>
              Remove point
            </button>
            <button className="ghost small" onClick={() => setDraft([])}>
              Discard
            </button>
          </div>
        )}
        <div className="row">
          <button className="ghost small" disabled={!canUndo || !!busy} title="Undo (Ctrl+Z)" onClick={undo}>
            ↶ Undo
          </button>
          <button className="ghost small" disabled={!canRedo || !!busy} title="Redo (Ctrl+Y)" onClick={redo}>
            ↷ Redo
          </button>
          <button className="ghost small" disabled={!canUndo || !!busy} onClick={clearSelection}>
            {start ? "Back to scan" : "Clear"}
          </button>
        </div>
        {view === "edit" && (
          <label className="dot-size">
            <span>Dot size</span>
            <input
              type="range"
              min={DOT_MIN}
              max={DOT_MAX}
              step={0.1}
              value={dotScale}
              onChange={(e) => changeDotScale(Number(e.target.value))}
            />
            <span className="dot-size-value">{Math.round(dotScale * 100)}%</span>
          </label>
        )}
        {seg && view === "edit" && (
          <p className="hint small warn">
            {seg.geometry_source === "vanishing"
              ? "Perspective estimated from straight lines in the photo, and the size is a guess. Check the white grid, and measure something for the exact tile size."
              : seg.geometry_source === "fallback"
                ? "No straight lines found: perspective and size are rough guesses. Align the yellow corners and measure something."
                : "The perspective is measured, but the tile size is still an estimate - a photo's depth is not exact. Measure one edge you know for the exact size."}
          </p>
        )}
        {seg && (
          <div className="measure">
            <div className="row">
              <button className={"small" + (measuring ? " active" : "")} onClick={() => setMeasuring(!measuring)}>
                {measuring ? "Cancel measuring" : measure ? "Measure again" : "Measure for exact size"}
              </button>
              <button className="ghost small" disabled={!quadEdited} onClick={() => {
                setQuad(seg.quad);
                setQuadEdited(false);
              }}>
                Reset corners
              </button>
            </div>
            {measure && (
              <label>
                Real length of the pink line (cm)
                <input
                  type="number"
                  min={1}
                  step={1}
                  autoFocus={measure.lengthMm === null}
                  value={measure.lengthMm === null ? "" : measure.lengthMm / 10}
                  onChange={(e) => {
                    const cm = Number(e.target.value);
                    setMeasure({ ...measure, lengthMm: cm > 0 ? cm * 10 : null });
                  }}
                />
              </label>
            )}
          </div>
        )}
        {seg && (
          <label>
            Width of yellow area (m)
            <input
              type="number"
              step={0.1}
              min={0.2}
              max={50}
              value={refWidthM}
              onChange={(e) => {
                if (!(Number(e.target.value) > 0)) return;
                setMeasure(null); // a typed width overrides the measured one
                setRefWidthM(Number(e.target.value));
                setWidthSet(true);
              }}
            />
            <small>
              {measure?.lengthMm
                ? "Set by your measurement: it sets the size of the whole room."
                : widthSet
                  ? "Your size. It sets the size of the whole room, so the tiles are right on every surface."
                  : "Estimated from the photo. Correct it if you know the real size: it sets the size of the whole room, so the tiles are right on every surface."}
            </small>
          </label>
        )}

        {fixMode && surface === "wall" && (
          <label className="check clad">
            <input type="checkbox" checked={clad} onChange={(e) => setClad(e.target.checked)} />
            This is a box or pillar: tile every side
          </label>
        )}
        {fixMode && (
          <button className="primary" disabled={!seg || !!busy} onClick={saveSurface}>
            Use this surface
          </button>
        )}

        {!fixMode && <h2>2. Marble</h2>}
        {!fixMode && marbles.length === 0 && <p className="hint">The catalog is empty. Add marbles in the Shop tab.</p>}
        {!fixMode && (
          <div className="picker">
            {marbles.map((m) => (
              <button
                key={m.id}
                className={"swatch" + (m.id === marbleId ? " active" : "")}
                onClick={() => setMarbleId(m.id)}
                title={`${m.name} · ${m.width_mm}×${m.height_mm} mm`}
              >
                <img src={m.image_url} alt="" />
                <span>{m.name}</span>
              </button>
            ))}
          </div>
        )}

        {!fixMode && (
          <>
        <h2>3. Laying</h2>
        <label>
          Pattern
          <select value={layout} onChange={(e) => setLayout(e.target.value as Layout)}>
            <option value="straight">Straight grid</option>
            <option value="staggered">Staggered (brick)</option>
            <option value="continuous">Continuous slab (no joints)</option>
          </select>
        </label>
        <label>
          Direction
          <select value={rotation} onChange={(e) => setRotation(Number(e.target.value))}>
            <option value={0}>Straight</option>
            <option value={90}>Rotated 90°</option>
            <option value={45}>Diagonal 45°</option>
          </select>
        </label>
          </>
        )}
        {!fixMode && layout !== "continuous" && (
          <div className="row">
            <label>
              Joint (mm)
              <input type="number" min={0} max={20} step={0.5} value={groutMm} onChange={(e) => setGroutMm(Number(e.target.value))} />
            </label>
            <label>
              Joint colour
              <input type="color" value={groutColor} onChange={(e) => setGroutColor(e.target.value)} />
            </label>
          </div>
        )}
        {seg && <p className="hint small">Segmentation: {seg.segmenter === "sam2" ? "AI (SAM 2)" : "basic (install AI models for better results)"}</p>}
      </aside>
    </div>
  );
}
