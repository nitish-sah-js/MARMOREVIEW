import { AdjustPanel } from "../components/AdjustPanel";
import { BenchmarkButton } from "../components/BenchmarkButton";
import { BeforeAfter } from "../components/BeforeAfter";
import { DeleteCross } from "../components/DeleteCross";
import { SplitEditor } from "../components/SplitEditor";
import { SurfaceChips } from "../components/SurfaceChips";
import { MAX_LINES, partsAfterAdd, partsAfterRemove } from "../lib/partition";
import { KINDS } from "./Catalogue";
import { useRoomView, type Props, TEXT, ORDER, productEdge } from "../hooks/useRoomView";
import { ErrorNote } from "../components/ErrorNote";
import { PhotoInput } from "../components/PhotoInput";
import { PresetButton } from "../components/PresetButton";
import { PresetPicker } from "../components/PresetPicker";

/** The room view: one room photo, the picked tiles laid automatically. */
export function RoomView(props: Props) {
  const { initial, onFix } = props;
  const {
    active,
    choosingFix,
    cladNote,
    composeError,
    composing,
    error,
    firstOf,
    fixTarget,
    kind,
    kindSurfaces,
    layers,
    maskVersion,
    mustChooseFix,
    onParts,
    onPhoto,
    openRoom,
    partInfo,
    partTileName,
    photo,
    photoBusy,
    pickedBox,
    pickProduct,
    preparing,
    redoSplit,
    removeError,
    removeLayer,
    removeTarget,
    removing,
    result,
    room,
    saveSplit,
    savingSplit,
    scanOk,
    selectedPart,
    skirting,
    skirtingAnswer,
    setChoosingFix,
    setKind,
    setPartTile,
    setRoomPreset,
    setSelectedPart,
    setSkirting,
    setSplitting,
    setSplitTool,
    snapSplit,
    splitError,
    splitHistory,
    splitTarget,
    splitting,
    splitTool,
    stagePhoto,
    stageRef,
    startOver,
    status,
    surfacesOf,
    targets,
    tray,
    trayActive,
    undoSplit,
    updateLayer,
    user,
  } = useRoomView(props);

  // The photo buttons are labels around a file input: they look disabled when it is.
  const busyLook = photoBusy ? " disabled" : "";
  const photoInputs = (
    <div className="photo-buttons">
      <label className={"button primary only-touch" + busyLook} aria-disabled={photoBusy || undefined}>
        <PhotoInput capture="environment" disabled={photoBusy} onFile={onPhoto} />
        Take a photo
      </label>
      <label className={"button primary-outline" + busyLook} aria-disabled={photoBusy || undefined}>
        <PhotoInput disabled={photoBusy} onFile={onPhoto} />
        Upload a photo
      </label>
    </div>
  );

  if (!photo) {
    return (
      <div className="room-start panel">
        <div className="pick-summary">
          <img src={initial.product.image_url} alt="" />
          <div>
            <span className="eyebrow">Your pick</span>
            <strong>{initial.product.name}</strong>
            <span className="hint">
              {initial.product.width_mm}×{initial.product.height_mm} mm · {initial.product.finish}
            </span>
          </div>
        </div>
        <h1>Now show us your room</h1>
        <p className="lead">
          Take or upload a photo of the room. We find the {TEXT[initial.kind].noun} and lay the tile in its real size
          – furniture stays where it is.
        </p>
        {photoInputs}
        {preparing && (
          <p className="preparing" role="status">
            <span className="spinner" />
            Preparing your photo…
          </p>
        )}
        <p className="hint">Tip: stand in a corner and hold the camera level, so more of the room is in view.</p>
        <PresetPicker disabled={photoBusy} onOpen={openRoom} />
        <ErrorNote message={error} />
      </div>
    );
  }

  return (
    <div className="room-view">
      <section className="room-stage">
        <div ref={stageRef} className={"stage-frame" + (composeError && result ? " stale" : "")}>
          {room && splitting && splitTarget ? (
            <SplitEditor
              imageUrl={room.image_url}
              maskUrl={`/files/scans/${room.id}/${splitTarget.id}.png?v=${maskVersion}`}
              width={room.width}
              height={room.height}
              lines={splitTarget.splits}
              selected={selectedPart}
              tool={splitTool}
              snap={snapSplit}
              onAddLine={(line) => {
                setSelectedPart(null);
                saveSplit([...splitTarget.splits, line], partsAfterAdd(splitTarget.parts));
              }}
              onMoveLine={(index, line) =>
                // same line, same sides (SplitEditor keeps its direction): the part tiles stay
                saveSplit(splitTarget.splits.map((l, i) => (i === index ? line : l)), splitTarget.parts)
              }
              busy={savingSplit}
              onPick={(key) => setSelectedPart(key)}
              onParts={onParts}
            />
          ) : room && result ? (
            <BeforeAfter before={stagePhoto ?? room.image_url} after={result} />
          ) : (
            <img className="stage-photo" src={stagePhoto ?? undefined} alt="Your room" />
          )}
          {status && (
            <div className="scan-overlay" role="status">
              <div className="scan-line" />
              <span className="scan-label">
                <span className="spinner" />
                {status}
              </span>
            </div>
          )}
          {composeError && result && !composing && <span className="stale-tag">Previous result</span>}
          {!status && composing && (
            <span className="updating" role="status">
              <span className="spinner" />
              Updating…
            </span>
          )}
        </div>
        {room && !scanOk && (
          <div className="notice">
            <span>Automatic placement isn't available right now.</span>
            <button className="small" onClick={() => onFix(room, undefined, kind)}>
              Select it by hand
            </button>
          </div>
        )}
        {room && scanOk && kindSurfaces.length === 0 && (
          <div className="notice">
            <span>We couldn't find a {TEXT[kind].noun} in this photo.</span>
            <button className="small" onClick={() => onFix(room, undefined, kind)}>
              Select it by hand
            </button>
          </div>
        )}
        {room && scanOk && active && (
          <p className="hint">
            The tile size is estimated from the photo. Fix a surface to measure an edge you know and get the exact size.
          </p>
        )}
        {error && !photoBusy && (
          <div className="notice failed" role="alert">
            <span className="error">{error}</span>
            <button className="small" onClick={startOver}>
              Choose another photo
            </button>
          </div>
        )}
        {composeError && (
          <p className="error" role="alert">
            Couldn't apply the latest change{result ? "; showing your previous result" : ""}. {composeError}
          </p>
        )}
      </section>

      <aside className="room-panel panel">
        {ORDER.some((k) => layers[k]) && (
          <ul className="layers" aria-label="In your room">
            {ORDER.map((k) => {
              const l = layers[k];
              if (!l) return null;
              return (
                <li key={k} className={"layer" + (k === kind ? " current" : "")}>
                  <button className="layer-pick" onClick={() => setKind(k)}>
                    <img src={l.product.image_url} alt="" />
                    <span>
                      <small>
                        {TEXT[k].pick}
                        {room && scanOk && surfacesOf(k).length === 0 && " · not found in this photo"}
                      </small>
                      <span className="layer-name">{l.product.name}</span>
                    </span>
                  </button>
                  <button className="layer-remove" aria-label={`Remove ${TEXT[k].subject}`} title="Remove" onClick={() => removeLayer(k)}>
                    ×
                  </button>
                </li>
              );
            })}
          </ul>
        )}

        <nav className="kind-tabs" aria-label="Product type">
          {KINDS.map((k) => (
            <button key={k.kind} className={kind === k.kind ? "active" : ""} onClick={() => setKind(k.kind)}>
              {k.label}
            </button>
          ))}
        </nav>

        {cladNote && <p className="hint">{cladNote}</p>}
        {active && kind !== "floor" && targets.length > 1 && (
          <SurfaceChips
            allLabel={TEXT[kind].all}
            surfaces={targets}
            value={targets.some((t) => t.id === active.target) ? active.target : "all"}
            onChange={(target) => updateLayer(kind, { target })}
          />
        )}

        {active && room && scanOk && !splitting && (
          <button
            className="ghost small"
            disabled={!splitTarget}
            title={splitTarget ? "" : pickedBox ? "A box's sides cannot be split into parts" : `Pick one ${TEXT[kind].noun} above first`}
            onClick={() => {
              setSplitting(true);
              setSplitTool(splitTarget && splitTarget.splits.length ? "pick" : "draw");
            }}
          >
            {splitTarget && splitTarget.splits.length
              ? `Edit parts of ${splitTarget.label.toLowerCase()}`
              : `Split ${splitTarget ? splitTarget.label.toLowerCase() : "a " + TEXT[kind].noun} into parts`}
          </button>
        )}
        {active && !splitTarget && !pickedBox && targets.length > 1 && !splitting && (
          <p className="hint">To split a {TEXT[kind].noun} into parts, pick it above.</p>
        )}
        {/* the disabled button's reason, as text: a phone never shows a tooltip */}
        {active && room && scanOk && pickedBox && !splitting && (
          <p className="hint">A box's sides cannot be split into parts.</p>
        )}
        {splitting && splitTarget && (
          <div className="split-panel">
            <div className="row">
              <button className={"small" + (splitTool === "draw" ? " active" : "")} aria-pressed={splitTool === "draw"}
                onClick={() => setSplitTool("draw")}>
                Draw line
              </button>
              <button className={"small" + (splitTool === "pick" ? " active" : "")} aria-pressed={splitTool === "pick"}
                disabled={!splitTarget.splits.length} onClick={() => setSplitTool("pick")}>
                Pick part
              </button>
            </div>
            <div className="row split-history">
              <button className="small ghost" disabled={savingSplit || !splitHistory.undo.length}
                title="Undo (Ctrl+Z)" onClick={undoSplit}>
                ↶ Undo
              </button>
              <button className="small ghost" disabled={savingSplit || !splitHistory.redo.length}
                title="Redo (Ctrl+Y)" onClick={redoSplit}>
                Redo ↷
              </button>
            </div>
            <p className="hint">
              {splitTool === "draw"
                ? splitTarget.splits.length >= MAX_LINES
                  ? `That's the most lines a ${TEXT[kind].noun} can have (${MAX_LINES}); remove one to draw another.`
                  : `Tap two points on the photo: the line through them splits the whole ${TEXT[kind].noun}.`
                : "Tap a part on the photo (or below), then pick its tile from the tray."}
              {splitTarget.splits.length > 0 && " Drag a line's dot to turn it, or the line to move it."}
            </p>
            {splitTarget.splits.length > 0 && (
              <div className="split-lines">
                {splitTarget.splits.map((_, i) => (
                  <button key={i} className="chip" disabled={savingSplit} title="Remove this line"
                    onClick={() => {
                      setSelectedPart(null);
                      saveSplit(splitTarget.splits.filter((__, j) => j !== i), partsAfterRemove(splitTarget.parts, i));
                    }}>
                    Line {i + 1} ×
                  </button>
                ))}
                <button className="chip ghost" disabled={savingSplit}
                  onClick={() => {
                    setSelectedPart(null);
                    saveSplit([], {});
                  }}>
                  Remove all
                </button>
              </div>
            )}
            {splitTarget.splits.length > 0 && partInfo.length > 0 && (
              <ul className="parts" aria-label="Parts">
                {partInfo.map((p) => (
                  <li key={p.key}>
                    <button className={"part" + (p.key === selectedPart ? " active" : "")}
                      onClick={() => {
                        setSelectedPart(p.key);
                        setSplitTool("pick");
                      }}>
                      <span className="part-no">{p.number}</span>
                      {partTileName(p.key)}
                    </button>
                  </li>
                ))}
              </ul>
            )}
            {selectedPart && (
              <div className="row">
                <button className="small" disabled={savingSplit} onClick={() => setPartTile(selectedPart, null)}>
                  No tile here
                </button>
                <button className="small ghost" disabled={savingSplit} onClick={() => setPartTile(selectedPart, undefined)}>
                  Main tile
                </button>
              </div>
            )}
            <ErrorNote message={splitError} />
            <button className="primary small" onClick={() => {
              setSplitting(false);
              setSelectedPart(null);
            }}>
              Done
            </button>
          </div>
        )}
        {!active && tray.length > 0 && <p className="hint tray-hint">Pick one to add it to your room.</p>}
        {tray.length === 0 && <p className="hint tray-hint">No products in this category yet.</p>}
        <div className="tray">
          {tray.map((p) => (
            <button
              key={p.id}
              className={"tray-item" + (trayActive(p.id) ? " active" : "")}
              aria-pressed={trayActive(p.id)}
              disabled={savingSplit}
              onClick={() => (splitting && selectedPart ? setPartTile(selectedPart, p.id) : pickProduct(p))}
              title={`${p.name} · ${p.width_mm}×${p.height_mm} mm`}
            >
              <img src={p.image_url} alt="" />
              <span className="tray-name">{p.name}</span>
              <span className="tray-size">
                {p.width_mm}×{p.height_mm}
              </span>
            </button>
          ))}
        </div>

        {active && (
          <AdjustPanel
            key={kind}
            subject={TEXT[kind].subject}
            look={active.look}
            onChange={(look) => updateLayer(kind, { look })}
            edge={kind === "countertop" ? active.edge ?? productEdge(active.product) : undefined}
            onEdgeChange={(edge) => updateLayer(kind, { edge })}
            skirting={kind !== "countertop" && skirtingAnswer !== "none" ? { on: skirting, onChange: setSkirting } : undefined}
          />
        )}

        <div className="room-actions">
          {result && !composing ? (
            <a className="button primary" href={result} download="my-room.jpg">
              Download
            </a>
          ) : (
            <span className="button primary disabled" aria-disabled="true">
              Download
            </span>
          )}
          {choosingFix && room && (
            <div className="fix-chooser" role="group" aria-label={`Which ${TEXT[kind].noun} is wrong?`}>
              <span className="hint">
                Which {TEXT[kind].noun} is wrong? Pick it to redraw it, or × to remove it (two {TEXT[kind].noun}s
                found as one: remove it, then add each on its own).
              </span>
              <div className="chips">
                {targets.map((t) => (
                  <span key={t.id} className="chip-pair">
                    <button className="chip" disabled={removing} onClick={() => onFix(room, firstOf(t.surfaceIds), kind)}>
                      {t.label}
                    </button>
                    <DeleteCross label={`Remove ${t.label}`} disabled={removing} onClick={() => removeTarget(t)} />
                  </span>
                ))}
                <button className="chip" disabled={removing} onClick={() => onFix(room, undefined, kind)}>
                  Add a missing {TEXT[kind].noun}
                </button>
                <button className="chip ghost" onClick={() => setChoosingFix(false)}>
                  Cancel
                </button>
              </div>
              {removeError && <p className="error" role="alert">{removeError}</p>}
            </div>
          )}
          <div className="row">
            <button
              className="ghost small"
              disabled={!room}
              aria-expanded={mustChooseFix ? choosingFix : undefined}
              onClick={() => {
                if (!room) return;
                if (mustChooseFix) setChoosingFix((c) => !c);
                else onFix(room, fixTarget, kind);
              }}
            >
              Fix a surface
            </button>
            <label className={"button ghost small" + busyLook} aria-disabled={photoBusy || undefined}>
              <PhotoInput disabled={photoBusy} onFile={onPhoto} />
              New photo
            </label>
          </div>
          {/* The room kept to start from again, and the saved rooms to start from instead. */}
          {/* only a room's owner keeps it as a preset (the admin has every room open) */}
          {room && room.mine !== false && !photoBusy && <PresetButton room={room} onChange={setRoomPreset} />}
          <PresetPicker collapsed disabled={photoBusy} watch={room?.preset?.name ?? ""} onOpen={openRoom} />
          {/* The admin marks a fully corrected room as ground truth (the benchmark). */}
          {user?.role === "admin" && room && !photoBusy && <BenchmarkButton roomId={room.id} scan={room.scan} />}
        </div>
      </aside>
    </div>
  );
}
