import { type Layout, type Surface } from "../api";
import { BeforeAfter } from "../components/BeforeAfter";
import { CanvasEditor, type LoopShape } from "../components/CanvasEditor";
import { useVisualize, DOT_MIN, DOT_MAX, TOOLS, SHAPE_HINTS, TOOL_HINTS, type Props } from "../hooks/useVisualize";

/** Customer side: upload a room, tap the surface, pick a marble, see it installed. */
export function Visualize(props: Props) {
  const { marbles } = props;
  const {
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
    finishDraft,
    fixMode,
    grid,
    groutColor,
    groutMm,
    layout,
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
    setWidthSet,
    shape,
    snap,
    start,
    surface,
    tool,
    undo,
    view,
    widthSet,
  } = useVisualize(props);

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
