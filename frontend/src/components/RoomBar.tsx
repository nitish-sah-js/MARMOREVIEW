import type { Marble } from "../api";
import { GroutIcon, ResetIcon } from "./icons";

interface Props {
  /** the section's name, "Wall" / "Floor" / "Countertop", or the surface selected in it, "Wall 2" */
  section: string;
  /** the tile laid in it */
  tile: Marble | undefined;
  /** said instead of one tile when the surfaces of the section have different ones */
  differs?: string;
  onReset: () => void;
  onGrout: () => void;
  /** nothing laid, nothing to reset */
  canReset: boolean;
}

/** Under the photo: the tile laid in this section, Reset, and Grout. */
export function RoomBar({ section, tile, differs, onReset, onGrout, canReset }: Props) {
  return (
    <div className="room-bar">
      <div className="room-bar-tile">
        {tile && differs ? (
          <span>
            <small>{section}</small>
            <strong>{differs}</strong>
          </span>
        ) : tile ? (
          <>
            <img src={tile.image_url} alt="" />
            <span>
              <small>{section}</small>
              <strong>{tile.name}</strong>
            </span>
          </>
        ) : (
          <span>
            <small>{section}</small>
            <strong className="none">No tile picked yet</strong>
          </span>
        )}
      </div>
      <div className="room-bar-actions">
        <button type="button" className="bar-btn" disabled={!canReset} onClick={onReset}>
          <ResetIcon />
          Reset
        </button>
        <button type="button" className="bar-btn" disabled={!tile} onClick={onGrout}>
          <GroutIcon />
          Grout
        </button>
      </div>
    </div>
  );
}
