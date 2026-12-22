import { useEffect, useState } from "react";

import type { Room } from "../api";
import { AdjustPanel } from "../components/AdjustPanel";
import { BenchmarkButton } from "../components/BenchmarkButton";
import { BeforeAfter } from "../components/BeforeAfter";
import { CopyLinkButton } from "../components/CopyLinkButton";
import { DeleteCross } from "../components/DeleteCross";
import { ErrorNote } from "../components/ErrorNote";
import { ExitFullscreenIcon, FullscreenIcon, UploadIcon } from "../components/icons";
import { GroutMenu } from "../components/GroutMenu";
import { PhotoInput } from "../components/PhotoInput";
import { PresetButton } from "../components/PresetButton";
import { PresetPicker } from "../components/PresetPicker";
import { RoomBar } from "../components/RoomBar";
import { RoomToolbar } from "../components/RoomToolbar";
import { SplitEditor } from "../components/SplitEditor";
import { SplitPanel } from "../components/SplitPanel";
import { SurfaceChips } from "../components/SurfaceChips";
import { LabelCheckPanel, LabelCheckPhoto, useCheckPointer } from "../components/LabelCheckView";
import { SurfaceHover } from "../components/SurfaceHover";
import { SECTIONS, TilePanel } from "../components/TilePanel";
import { useFullscreen } from "../hooks/useFullscreen";
import { useLabelCheck } from "../hooks/useLabelCheck";
import { useStored } from "../hooks/useStored";
import { useSurfaceMap } from "../hooks/useSurfaceMap";
import { useRoomView, type Props as ViewProps, TEXT } from "../hooks/useRoomView";
import { fullscreenKey } from "../lib/keys";
import { partsAfterAdd } from "../lib/partition";
import { isStringArray, isTileView, pushRecent } from "../lib/recentTiles";
import { productEdge } from "../lib/surfaceTiles";

interface Props extends ViewProps {
  /** the way back to the products */
  onBack: () => void;
  /** to the first screen, to start another room */
  onChangeRoom: () => void;
}

/** The room view: one room photo, the picked tiles laid automatically. The photo with its tools
 *  on the left, the tiles on the right. */
export function RoomView(props: Props) {
  const { initial, onFix, onBack, onChangeRoom } = props;
  const v = useRoomView(props);
  const guest = v.user?.role === "guest"; // a phone that scanned the QR: it lays tiles, the seller corrects rooms
  const { active, kind, room, result, scanOk, splitting, splitTarget, photoBusy, composing, composeError, status } = v;
  const [grouting, setGrouting] = useState(false);
  // which wall is which: the surface under the mouse, or the one whose button is, lit on the photo
  const surfaceMap = useSurfaceMap(room, v.maskVersion, scanOk && !splitting);
  const [pointed, setPointed] = useState<string | null>(null);
  // the admin's model check: the label model's floor / wall / countertop against what the scan tiles
  const [checking, setChecking] = useState(false);
  const canCheck = v.user?.role === "admin" && !!room && scanOk;
  const modelCheck = useLabelCheck(room?.id ?? null, v.maskVersion, checking && canCheck);
  const checkPointer = useCheckPointer(modelCheck);
  const showCheck = checking && canCheck && !splitting;
  const { full, toggle: toggleFull } = useFullscreen(v.stageRef);
  // what each person likes kept between visits: list or grid, and the tiles used last
  const who = v.user?.id ?? "";
  const [view, setView] = useStored(`mv.tileView.${who}`, "grid" as "grid" | "list", isTileView);
  const [recentIds, setRecentIds] = useStored<string[]>(`mv.recentTiles.${who}`, [], isStringArray);
  const recent = recentIds.flatMap((id) => v.tray.filter((p) => p.id === id));

  // F: the photo full screen and back (not while typing, in the split editor or in the grout dialog)
  const canFull = !!result && !splitting && !grouting;
  useEffect(() => {
    if (!canFull && !full) return;
    const onKey = (e: KeyboardEvent) => {
      if (!fullscreenKey(e)) return;
      e.preventDefault();
      void toggleFull();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [canFull, full, toggleFull]);

  // The photo buttons are labels around a file input: they look disabled when it is.
  const busyLook = photoBusy ? " disabled" : "";
  const photoInputs = (
    <div className="photo-buttons">
      <label className={"button primary only-touch" + busyLook} aria-disabled={photoBusy || undefined}>
        <PhotoInput capture="environment" disabled={photoBusy} onFile={v.onPhoto} />
        Take a photo
      </label>
      <label className={"button primary-outline" + busyLook} aria-disabled={photoBusy || undefined}>
        <PhotoInput disabled={photoBusy} onFile={v.onPhoto} />
        Upload a photo
      </label>
    </div>
  );

  if (!v.photo) {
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
        {v.preparing && (
          <p className="preparing" role="status">
            <span className="spinner" />
            Preparing your photo…
          </p>
        )}
        <p className="hint">Tip: stand in a corner and hold the camera level, so more of the room is in view.</p>
        <PresetPicker disabled={photoBusy} onOpen={v.openRoom} />
        <ErrorNote message={v.error} />
      </div>
    );
  }

  const section = SECTIONS.find((s) => s.kind === kind)!.label;
  const noun = TEXT[kind].noun;
  const selected = v.targets.find((t) => t.id === v.at); // the wall the buttons say, if one
  const splitLabel = splitTarget && splitTarget.splits.length ? "Edit parts" : "Split into parts";
  const splitTitle = !active
    ? "Pick a tile first"
    : splitTarget
      ? `${splitLabel} of ${splitTarget.label.toLowerCase()}`
      : v.pickedBox
        ? "A box's sides cannot be split into parts"
        : `Pick one ${noun} first`;

  const selectByHand = (inRoom: Room) =>
    !guest && (
      <button className="small" onClick={() => onFix(inRoom, undefined, kind)}>
        Select it by hand
      </button>
    );

  // What the Menu holds: the laying options, the room's own tools, and what is left of the old panel.
  const menu = (
    <>
      {active && (
        <AdjustPanel
          key={kind}
          subject={TEXT[kind].subject}
          look={active.look}
          differs={v.differs}
          onChange={(look) => v.changeActive({ look })}
          edge={kind === "countertop" ? active.edge ?? productEdge(active.product) : undefined}
          onEdgeChange={(edge) => v.changeActive({ edge })}
          skirting={kind !== "countertop" && v.skirtingAnswer !== "none" ? { on: v.skirting, onChange: v.setSkirting } : undefined}
        />
      )}
      <div className="menu-group">
        {active && (
          <button type="button" className="ghost small" onClick={v.removeTile}>
            {selected ? `Remove the tile on ${selected.label}` : `Remove the ${noun} tile`}
          </button>
        )}
        <label className={"button ghost small only-touch" + busyLook} aria-disabled={photoBusy || undefined}>
          <PhotoInput capture="environment" disabled={photoBusy} onFile={v.onPhoto} />
          Take a photo
        </label>
        {room && !guest && <CopyLinkButton />}
        {/* only a room's owner keeps it as a preset (the admin has every room open) */}
        {room && room.mine !== false && !photoBusy && <PresetButton room={room} onChange={v.setRoomPreset} />}
        <PresetPicker collapsed disabled={photoBusy} watch={room?.preset?.name ?? ""} onOpen={v.openRoom} />
        {/* The admin marks a fully corrected room as ground truth (the benchmark). */}
        {v.user?.role === "admin" && room && !photoBusy && <BenchmarkButton roomId={room.id} scan={room.scan} />}
        {canCheck && (
          <button type="button" className="ghost small" aria-pressed={checking} onClick={() => setChecking((c) => !c)}>
            {checking ? "Hide the model check" : "Model check: the label model against our scan"}
          </button>
        )}
      </div>
    </>
  );

  return (
    <div className="room-view">
      <section className="room-stage">
        <RoomToolbar
          onBack={onBack}
          onChangeRoom={onChangeRoom}
          edit={guest ? undefined : {
            disabled: !room,
            expanded: v.mustChooseFix ? v.choosingFix : undefined,
            onClick: () => {
              if (!room) return;
              if (v.mustChooseFix) v.setChoosingFix((c) => !c);
              else onFix(room, v.fixTarget, kind);
            },
          }}
          split={{
            disabled: !(active && room && scanOk && splitTarget) && !splitting,
            active: splitting,
            title: splitTitle,
            onClick: () => {
              if (splitting) return v.setSplitting(false);
              v.setSplitting(true);
              v.setSplitTool(splitTarget && splitTarget.splits.length ? "pick" : "draw");
            },
          }}
          download={result && !composing ? result : null}
          menu={menu}
        />

        {v.choosingFix && room && (
          <div className="fix-chooser" role="group" aria-label={`Which ${noun} is wrong?`}>
            <span className="hint">
              Which {noun} is wrong? Pick it to redraw it, or × to remove it (two {noun}s found as one: remove it, then add
              each on its own).
            </span>
            <div className="chips">
              {v.targets.map((t) => (
                <span key={t.id} className="chip-pair">
                  <button className="chip" disabled={v.removing} onClick={() => onFix(room, v.firstOf(t.surfaceIds), kind)}>
                    {t.label}
                  </button>
                  <DeleteCross label={`Remove ${t.label}`} disabled={v.removing} onClick={() => v.removeTarget(t)} />
                </span>
              ))}
              <button className="chip" disabled={v.removing} onClick={() => onFix(room, undefined, kind)}>
                Add a missing {noun}
              </button>
              <button className="chip ghost" onClick={() => v.setChoosingFix(false)}>
                Cancel
              </button>
            </div>
            {v.removeError && <p className="error" role="alert">{v.removeError}</p>}
          </div>
        )}

        <div ref={v.stageRef} className={"stage-frame" + (composeError && result ? " stale" : "") + (full ? " is-full" : "")}>
          {room && splitting && splitTarget ? (
            <SplitEditor
              imageUrl={room.image_url}
              maskUrl={`/files/scans/${room.id}/${splitTarget.id}.png?v=${v.maskVersion}`}
              width={room.width}
              height={room.height}
              lines={splitTarget.splits}
              selected={v.selectedPart}
              tool={v.splitTool}
              snap={v.snapSplit}
              plane={splitTarget}
              onAddLine={(line) => {
                v.setSelectedPart(null);
                v.saveSplit([...splitTarget.splits, line], partsAfterAdd(splitTarget.parts));
              }}
              onMoveLine={(index, line) =>
                // same line, same sides (SplitEditor keeps its direction): the part tiles stay
                v.saveSplit(splitTarget.splits.map((l, i) => (i === index ? line : l)), splitTarget.parts)
              }
              busy={v.savingSplit}
              onPick={(key) => v.setSelectedPart(key)}
              onParts={v.onParts}
            />
          ) : showCheck ? (
            <LabelCheckPhoto state={modelCheck} pointer={checkPointer}>
              {room && result ? (
                <BeforeAfter before={v.stagePhoto ?? room.image_url} after={result} />
              ) : (
                <img className="stage-photo" src={v.stagePhoto ?? undefined} alt="Your room" />
              )}
            </LabelCheckPhoto>
          ) : (
            <SurfaceHover map={surfaceMap} pointed={pointed === "all" ? v.targets.map((t) => t.id) : pointed ? [pointed] : null}>
              {room && result ? (
                <BeforeAfter before={v.stagePhoto ?? room.image_url} after={result} />
              ) : (
                <img className="stage-photo" src={v.stagePhoto ?? undefined} alt="Your room" />
              )}
            </SurfaceHover>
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
          {result && !splitting && (
            <button type="button" className="stage-btn full-toggle" aria-pressed={full}
              aria-label={full ? "Exit full screen" : "Full screen"} title={(full ? "Exit full screen" : "Full screen") + " (F)"}
              onClick={() => void toggleFull()}>
              {full ? <ExitFullscreenIcon /> : <FullscreenIcon />}
            </button>
          )}
          <label className={"stage-btn round-upload" + busyLook} aria-disabled={photoBusy || undefined} title="Upload a new photo">
            <PhotoInput disabled={photoBusy} onFile={v.onPhoto} />
            <UploadIcon />
            <span className="sr-only">New photo</span>
          </label>
        </div>

        {showCheck && <LabelCheckPanel state={modelCheck} pointer={checkPointer} />}

        <RoomBar
          section={selected?.label ?? section}
          tile={active?.product}
          differs={v.mixed ? `Differs by ${noun}` : undefined}
          canReset={v.laidKinds.length > 0}
          onReset={v.resetRoom}
          onGrout={() => setGrouting(true)}
        />

        {room && !scanOk && (
          <div className="notice">
            <span>Automatic placement isn't available right now.</span>
            {selectByHand(room)}
          </div>
        )}
        {room && scanOk && v.kindSurfaces.length === 0 && (
          <div className="notice">
            <span>We couldn't find a {noun} in this photo.</span>
            {selectByHand(room)}
          </div>
        )}
        {room && scanOk && active && (
          <p className="hint">
            The tile size is estimated from the photo.
            {!guest && " Edit a surface to measure an edge you know and get the exact size."}
          </p>
        )}
        {v.error && !photoBusy && (
          <div className="notice failed" role="alert">
            <span className="error">{v.error}</span>
            <button className="small" onClick={v.startOver}>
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
        <TilePanel
          kind={kind}
          onKind={v.setKind}
          laid={v.laidKinds}
          tiles={v.tray}
          isActive={v.trayActive}
          current={v.mixed ? undefined : active?.product}
          mixed={v.mixed}
          disabled={v.savingSplit}
          view={view}
          onView={setView}
          recent={recent}
          onPick={(p) => {
            if (splitting && v.selectedPart) return v.setPartTile(v.selectedPart, p.id);
            v.pickProduct(p);
            setRecentIds(pushRecent(recentIds, p.id));
          }}
        >
          {v.cladNote && <p className="hint">{v.cladNote}</p>}
          {scanOk && kind !== "floor" && v.targets.length > 1 && (
            <SurfaceChips allLabel={TEXT[kind].all} surfaces={v.targets} value={v.at} onChange={v.selectTarget} onPoint={setPointed} />
          )}
          {active && !splitTarget && !v.pickedBox && v.targets.length > 1 && !splitting && (
            <p className="hint">To split a {noun} into parts, pick it above.</p>
          )}
          {/* the disabled button's reason, as text: a phone never shows a tooltip */}
          {active && room && scanOk && v.pickedBox && !splitting && <p className="hint">A box's sides cannot be split into parts.</p>}
          {splitting && splitTarget && (
            <SplitPanel
              noun={noun}
              lines={splitTarget.splits}
              parts={splitTarget.parts}
              partInfo={v.partInfo}
              tool={v.splitTool}
              onTool={v.setSplitTool}
              selected={v.selectedPart}
              onSelect={v.setSelectedPart}
              busy={v.savingSplit}
              error={v.splitError}
              history={v.splitHistory}
              onUndo={v.undoSplit}
              onRedo={v.redoSplit}
              onSave={v.saveSplit}
              onPartTile={v.setPartTile}
              partTileName={v.partTileName}
              onDone={() => {
                v.setSplitting(false);
                v.setSelectedPart(null);
              }}
            />
          )}
        </TilePanel>
      </aside>

      {grouting && active && (
        <GroutMenu look={active.look} differs={v.differs} onChange={(look) => v.changeActive({ look })} onClose={() => setGrouting(false)} />
      )}
    </div>
  );
}
