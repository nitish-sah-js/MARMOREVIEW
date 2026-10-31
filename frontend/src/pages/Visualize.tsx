import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, type Layout, type Marble, type Pt, type Room, type Scan, type Segmentation, type Surface } from "../api";
import { BeforeAfter } from "../components/BeforeAfter";
import { CanvasEditor, type ClickPoint, type TileGrid } from "../components/CanvasEditor";
import { planeDistance, rectangleAspect } from "../homography";

interface Measure {
  line: [Pt, Pt];
  lengthMm: number | null; // null until the user types the real length
}

interface Props {
  marbles: Marble[];
  /** Fix mode: edit this already-uploaded room and save the surface into its scan. */
  room?: Room;
  kind?: Surface;
  /** id of the scan surface this selection replaces */
  replaces?: string;
  onDone?: (scan: Scan) => void;
}

/** Customer side: upload a room, tap the surface, pick a marble, see it installed. */
export function Visualize({ marbles, room: givenRoom, kind, replaces, onDone }: Props) {
  const fixMode = !!givenRoom;
  const [room, setRoom] = useState<Room | null>(givenRoom ?? null);
  const [surface, setSurface] = useState<Surface>(kind ?? "floor");
  const [points, setPoints] = useState<ClickPoint[]>([]);
  const [seg, setSeg] = useState<Segmentation | null>(null);
  const [quad, setQuad] = useState<Pt[] | null>(null);
  const [quadEdited, setQuadEdited] = useState(false);
  const [refWidthM, setRefWidthM] = useState(3);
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
      const r = await api.createRoom(file);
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
      });
      onDone(scan);
    } catch (e) {
      setError((e as Error).message);
      setBusy(null);
    }
  }

  function resetSelection() {
    setPoints([]);
    setSeg(null);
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
    if (next >= 0.05 && next <= 200) setRefWidthM(next);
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

  async function runSegment(next: ClickPoint[], surf: Surface = surface) {
    if (!room || !next.some((p) => p.label === 1)) return;
    setBusy("Finding the surface…");
    setError(null);
    try {
      const s = await api.segment(
        room.id,
        next.map((p) => [Math.round(p.x), Math.round(p.y)] as Pt),
        next.map((p) => p.label),
        surf,
      );
      setSeg(s);
      setQuad(s.quad);
      setQuadEdited(false);
      setRefWidthM(Math.round(s.quad_width_mm / 100) / 10);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  function addPoint(p: ClickPoint) {
    const next = [...points, p];
    setPoints(next);
    runSegment(next);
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
  }, [room, seg, quad, quadEdited, marbleId, refWidthM, layout, groutMm, groutColor, rotation]);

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
                onAddPoint={addPoint}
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
                  : "Click the surface to select it. Right-click (or Shift+click) to exclude furniture or rugs. The white lines show where the tile joints will go: drag the yellow corners until they run parallel to real lines (old joints, wall base)."}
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
        <div className="row">
          <button className="ghost small" disabled={!points.length} onClick={() => {
            const next = points.slice(0, -1);
            setPoints(next);
            if (next.some((p) => p.label === 1)) runSegment(next);
            else resetSelection();
          }}>
            Undo point
          </button>
          <button className="ghost small" disabled={!points.length} onClick={resetSelection}>
            Clear
          </button>
        </div>
        {seg && seg.geometry_source !== "points" && view === "edit" && (
          <p className="hint small warn">
            {seg.geometry_source === "vanishing"
              ? "Perspective estimated from straight lines in the photo, and the size is a guess. Check the white grid, and measure something for the exact tile size."
              : "No straight lines found: perspective and size are rough guesses. Align the yellow corners and measure something."}
          </p>
        )}
        {seg && (
          <div className="measure">
            <div className="row">
              <button className={"ghost small" + (measuring ? " active" : "")} onClick={() => setMeasuring(!measuring)}>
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
              }}
            />
            <small>{measure?.lengthMm ? "Set by your measurement." : "Estimated automatically. Correct it if you know the real size; it scales the tiles."}</small>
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
