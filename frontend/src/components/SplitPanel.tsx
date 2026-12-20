import type { PartInfo, SplitLine } from "../lib/partition";
import { MAX_LINES, partsAfterRemove } from "../lib/partition";
import { ErrorNote } from "./ErrorNote";
import type { SplitTool } from "./SplitEditor";

interface Props {
  /** what the surface is called ("wall") */
  noun: string;
  lines: SplitLine[];
  parts: Record<string, string | null>;
  partInfo: PartInfo[];
  tool: SplitTool;
  onTool: (tool: SplitTool) => void;
  selected: string | null;
  onSelect: (key: string | null) => void;
  busy: boolean;
  error: string | null;
  history: { undo: unknown[]; redo: unknown[] };
  onUndo: () => void;
  onRedo: () => void;
  /** save the surface's lines and part tiles */
  onSave: (lines: SplitLine[], parts: Record<string, string | null>) => void;
  onPartTile: (key: string, tile: string | null | undefined) => void;
  partTileName: (key: string) => string;
  onDone: () => void;
}

/** The controls of the split mode: draw or pick, undo and redo, the lines and the parts. The tile of
 *  the picked part is chosen in the list beside it. */
export function SplitPanel(p: Props) {
  const { noun, lines, selected, busy } = p;
  return (
    <div className="split-panel">
      <div className="row">
        <button className={"small" + (p.tool === "draw" ? " active" : "")} aria-pressed={p.tool === "draw"}
          onClick={() => p.onTool("draw")}>
          Draw line
        </button>
        <button className={"small" + (p.tool === "pick" ? " active" : "")} aria-pressed={p.tool === "pick"}
          disabled={!lines.length} onClick={() => p.onTool("pick")}>
          Pick part
        </button>
      </div>
      <div className="row split-history">
        <button className="small ghost" disabled={busy || !p.history.undo.length} title="Undo (Ctrl+Z)" onClick={p.onUndo}>
          ↶ Undo
        </button>
        <button className="small ghost" disabled={busy || !p.history.redo.length} title="Redo (Ctrl+Y)" onClick={p.onRedo}>
          Redo ↷
        </button>
      </div>
      <p className="hint">
        {p.tool === "draw"
          ? lines.length >= MAX_LINES
            ? `That's the most lines a ${noun} can have (${MAX_LINES}); remove one to draw another.`
            : `Tap two points on the photo: the line through them splits the whole ${noun}. The dotted lines are its halves: draw near one and your line goes onto it.`
          : "Tap a part on the photo (or below), then pick its tile from the list."}
        {lines.length > 0 && " Drag a line's dot to turn it, or the line to move it."}
      </p>
      {lines.length > 0 && (
        <div className="split-lines">
          {lines.map((_, i) => (
            <button key={i} className="chip" disabled={busy} title="Remove this line"
              onClick={() => {
                p.onSelect(null);
                p.onSave(lines.filter((__, j) => j !== i), partsAfterRemove(p.parts, i));
              }}>
              Line {i + 1} ×
            </button>
          ))}
          <button className="chip ghost" disabled={busy}
            onClick={() => {
              p.onSelect(null);
              p.onSave([], {});
            }}>
            Remove all
          </button>
        </div>
      )}
      {lines.length > 0 && p.partInfo.length > 0 && (
        <ul className="parts" aria-label="Parts">
          {p.partInfo.map((part) => (
            <li key={part.key}>
              <button className={"part" + (part.key === selected ? " active" : "")}
                onClick={() => {
                  p.onSelect(part.key);
                  p.onTool("pick");
                }}>
                <span className="part-no">{part.number}</span>
                {p.partTileName(part.key)}
              </button>
            </li>
          ))}
        </ul>
      )}
      {selected && (
        <div className="row">
          <button className="small" disabled={busy} onClick={() => p.onPartTile(selected, null)}>
            No tile here
          </button>
          <button className="small ghost" disabled={busy} onClick={() => p.onPartTile(selected, undefined)}>
            Main tile
          </button>
        </div>
      )}
      <ErrorNote message={p.error} />
      <button className="primary small" onClick={p.onDone}>
        Done
      </button>
    </div>
  );
}
