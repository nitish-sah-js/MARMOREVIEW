import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent, type ReactNode } from "react";

import type { LabelCheckState } from "../hooks/useLabelCheck";
import { KINDS, kindAt, overlayPixels, pct, ratio, saidAt, type CheckKind } from "../lib/labelCheck";

const KIND_LABEL: Record<CheckKind, string> = { floor: "Floor", wall: "Wall", countertop: "Countertop" };

/** What the photo and the panel share: the point under the mouse and the kind kept shown. */
export function useCheckPointer(state: LabelCheckState) {
  const [point, setPoint] = useState<[number, number] | null>(null);
  const [pinned, setPinned] = useState<CheckKind | null>(null);
  const { maps, check } = state;
  const hovered = maps && point ? kindAt(maps, point[0], point[1]) : null;
  return {
    pinned,
    togglePin: (k: CheckKind) => setPinned((p) => (p === k ? null : k)),
    shown: pinned ?? hovered,
    said: maps && check && point ? saidAt(maps, check, point[0], point[1]) : null,
    onMove: (e: ReactPointerEvent<HTMLDivElement>) => {
      if (e.pointerType !== "mouse" || e.buttons) return setPoint(null);
      const r = e.currentTarget.getBoundingClientRect();
      setPoint([(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height]);
    },
    onLeave: () => setPoint(null),
  };
}
export type CheckPointer = ReturnType<typeof useCheckPointer>;

/** The admin's model check over the room photo: the kind under the mouse (or the one kept shown) in
 *  light orange where the label model has it, light blue where our scan tiles it, stripes of both
 *  where both do. It only looks: every press goes to the picture. */
export function LabelCheckPhoto({ state, pointer, children }: { state: LabelCheckState; pointer: CheckPointer; children: ReactNode }) {
  const { maps } = state;
  const { shown } = pointer;
  const canvas = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const ctx = canvas.current?.getContext("2d");
    if (!ctx || !maps) return;
    ctx.clearRect(0, 0, maps.width, maps.height);
    if (shown) ctx.putImageData(new ImageData(overlayPixels(maps, shown) as ImageData["data"], maps.width, maps.height), 0, 0);
  }, [maps, shown]);

  return (
    <div className="label-check" onPointerMove={pointer.onMove} onPointerLeave={pointer.onLeave}>
      {children}
      {maps && (
        <div className="label-check-light" aria-hidden="true">
          <canvas ref={canvas} width={maps.width} height={maps.height} />
        </div>
      )}
    </div>
  );
}

/** The numbers of the model check, every kind, at the photo's full size; a row keeps its kind shown. */
export function LabelCheckPanel({ state, pointer }: { state: LabelCheckState; pointer: CheckPointer }) {
  const { check, error, loading } = state;
  const { shown, pinned, said } = pointer;
  return (
    <div className="label-check-panel" role="group" aria-label="Model check">
      <div className="label-check-legend">
        <strong>Model check</strong>
        <span><i className="swatch model" /> label model</span>
        <span><i className="swatch ours" /> our scan</span>
        <span><i className="swatch both" /> both</span>
      </div>
      {loading && <p className="hint">Checking the model…</p>}
      {error && <p className="error" role="alert">{error}</p>}
      {check && (
        <>
          <table>
            <thead>
              <tr>
                <th />
                <th title="what the label model called it, as a share of the photo">Model</th>
                <th title="what our scan tiles as it, as a share of the photo">Ours</th>
                <th title="both">Both</th>
                <th title="the model's, not tiled by us">Model only</th>
                <th title="tiled by us, not the model's">Ours only</th>
                <th title="of what the model called it, the share we tile">Kept</th>
                <th title="overlap over union">IoU</th>
              </tr>
            </thead>
            <tbody>
              {KINDS.map((k) => {
                const n = check.kinds[k];
                return (
                  <tr key={k} className={(shown === k ? "on" : "") + (pinned === k ? " pinned" : "")}
                    onClick={() => pointer.togglePin(k)} title="Click to keep this kind shown">
                    <th>{KIND_LABEL[k]}</th>
                    <td>{pct(n.model_pct)}</td>
                    <td>{pct(n.ours_pct)}</td>
                    <td>{pct(n.both_pct)}</td>
                    <td>{pct(n.model_only_pct)}</td>
                    <td>{pct(n.ours_only_pct)}</td>
                    <td>{ratio(n.kept)}</td>
                    <td>{n.iou === null ? "—" : n.iou.toFixed(2)}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <p className="hint">
            {said
              ? `Here the model says ${said.className ? `"${said.className}" (${said.code})` : said.code}; our scan tiles ${said.ours ?? "nothing"}.`
              : pinned
                ? `${KIND_LABEL[pinned]} is kept shown: click its row again to let go.`
                : "Hover the photo to show a kind; click a row to keep it shown."}
          </p>
          {check.source === "scan-labels" && (
            <p className="hint">
              This scan is older (version {check.scan_version}) and did not keep the model's own output, so "Model" is the
              scan's labels after its own fixes. Scan the room again to see the model's own.
            </p>
          )}
        </>
      )}
    </div>
  );
}
