import { useMemo, useState, type ReactNode } from "react";

import type { Kind, Marble } from "../api";
import { SORTS, searchTiles, sortTiles, type TileSort } from "../lib/tileList";
import { GridIcon, ListIcon, SearchIcon } from "./icons";

/** The three sections of a room, in the order they are tried. */
export const SECTIONS: { kind: Kind; label: string }[] = [
  { kind: "wall", label: "Wall" },
  { kind: "floor", label: "Floor" },
  { kind: "countertop", label: "Countertop" },
];

interface Props {
  kind: Kind;
  onKind: (kind: Kind) => void;
  /** the sections that have a tile laid (a dot on their tab) */
  laid: Kind[];
  /** the section's products */
  tiles: Marble[];
  /** shown as chosen (in split mode, the picked part's tile) */
  isActive: (id: string) => boolean;
  /** the tile laid now in this section, for the card under the list */
  current: Marble | undefined;
  /** the section's surfaces have different tiles: none is the current one, and none is missing */
  mixed?: boolean;
  disabled?: boolean;
  onPick: (tile: Marble) => void;
  /** list or grid, kept by the page between visits */
  view: "grid" | "list";
  onView: (view: "grid" | "list") => void;
  /** the section's tiles used last, newest first */
  recent?: Marble[];
  /** chips, notes and the split controls: what belongs between the tabs and the list */
  children?: ReactNode;
}

/** The right-hand side of the room view: the section tabs, a search, the sort and the list /
 *  grid switch, and the section's tiles. */
export function TilePanel({ kind, onKind, laid, tiles, isActive, current, mixed, disabled, onPick, view, onView, recent = [], children }: Props) {
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<TileSort>("new");
  const shown = useMemo(() => sortTiles(searchTiles(tiles, query), sort), [tiles, query, sort]);

  return (
    <div className="tile-panel">
      <nav className="kind-tabs" aria-label="Product type">
        {SECTIONS.map((s) => (
          <button key={s.kind} className={kind === s.kind ? "active" : ""} aria-pressed={kind === s.kind} onClick={() => onKind(s.kind)}>
            {s.label}
            {laid.includes(s.kind) && <span className="tab-dot" title="A tile is laid here" />}
          </button>
        ))}
      </nav>

      {children}

      <div className="tile-tools">
        <label className="tile-search">
          <SearchIcon />
          <input type="search" placeholder="Search tiles" aria-label="Search tiles" value={query}
            onChange={(e) => setQuery(e.target.value)} />
        </label>
        <div className="view-toggle" role="group" aria-label="How the tiles are shown">
          <button type="button" aria-label="List" aria-pressed={view === "list"} onClick={() => onView("list")}>
            <ListIcon />
          </button>
          <button type="button" aria-label="Grid" aria-pressed={view === "grid"} onClick={() => onView("grid")}>
            <GridIcon />
          </button>
        </div>
      </div>
      <label className="tile-sort">
        <span className="sr-only">Sort tiles</span>
        <select value={sort} onChange={(e) => setSort(e.target.value as TileSort)}>
          {SORTS.map((s) => (
            <option key={s.value} value={s.value}>{s.label}</option>
          ))}
        </select>
      </label>

      {recent.length > 1 && !query.trim() && (
        <div className="recent" role="group" aria-label="Recently used">
          <span className="recent-label">Recently used</span>
          <div className="recent-row">
            {recent.map((p) => (
              <button key={p.id} type="button" className={"recent-item" + (isActive(p.id) ? " active" : "")}
                aria-label={`Recently used: ${p.name}`} aria-pressed={isActive(p.id)} disabled={disabled} onClick={() => onPick(p)}>
                <img src={p.image_url} alt="" loading="lazy" decoding="async" />
              </button>
            ))}
          </div>
        </div>
      )}
      {tiles.length === 0 && <p className="hint tray-hint">No products in this category yet.</p>}
      {tiles.length > 0 && shown.length === 0 && <p className="hint tray-hint">No tile matches "{query}".</p>}
      {shown.length > 0 && !current && !mixed && <p className="hint tray-hint">Pick one to add it to your room.</p>}
      <div className={"tray" + (view === "list" ? " as-list" : "")}>
        {shown.map((p) => (
          <button
            key={p.id}
            className={"tray-item" + (isActive(p.id) ? " active" : "")}
            aria-pressed={isActive(p.id)}
            disabled={disabled}
            onClick={() => onPick(p)}
            title={`${p.name} · ${p.width_mm}×${p.height_mm} mm`}
          >
            <img src={p.image_url} alt="" loading="lazy" decoding="async" />
            <span className="tray-text">
              <span className="tray-name">{p.name}</span>
              <span className="tray-size">
                {p.width_mm}×{p.height_mm}
                {view === "list" && ` mm · ${p.finish}`}
              </span>
            </span>
          </button>
        ))}
      </div>

      {current && (
        <div className="tile-card" aria-label="The tile laid">
          <img src={current.image_url} alt="" />
          <div>
            <strong>{current.name}</strong>
            <span>Size: {current.width_mm}×{current.height_mm} mm</span>
            <span className="tile-finish">{current.finish}</span>
          </div>
        </div>
      )}
    </div>
  );
}
