import { useEffect, useRef } from "react";

import { type EdgeProfile, type Finish } from "../api";
import { CloseIcon, PlusIcon, SearchIcon } from "../components/icons";
import { colourLabel, MAX_COLLECTION_CHARS, TILE_COLOURS } from "../lib/colours";
import { EdgeProfilePreview, edgeSummary } from "../components/EdgeProfilePreview";
import { tileLink } from "../lib/restore";
import { EDGE_PROFILES } from "../lib/edgeProfiles";
import { DeleteCross } from "../components/DeleteCross";
import { cardId, useSellerConsole, SURFACES, MIN_SIDE_MM, MAX_SIDE_MM, OVERHANG_PRESETS, MIN_THICKNESS_MM, MAX_THICKNESS_MM, MIN_OVERHANG_MM, MAX_OVERHANG_MM, MM_INPUT_STEP, THICKNESS_PRESETS, FILTERS, FINISH_FILTERS, type Props } from "../hooks/useSellerConsole";
import { ErrorNote } from "../components/ErrorNote";
import { PhotoInput } from "../components/PhotoInput";
import { TileScanner } from "../components/TileScanner";

/** A row of choices, one of them in force (a filter). */
function Chips<T extends string>({ label, value, options, onPick }: {
  label: string;
  value: T;
  options: { key: T; label: string }[];
  onPick: (key: T) => void;
}) {
  return (
    <div className="chips" role="group" aria-label={label}>
      {options.map((o) => (
        <button key={o.key} type="button" className={"chip" + (value === o.key ? " active" : "")}
          aria-pressed={value === o.key} onClick={() => onPick(o.key)}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** Seller side (at #seller): the seller's own catalogue. Nobody else sees it but the admin. */
export function SellerConsole(props: Props) {
  const {
    busy,
    canSave,
    commitOverhang,
    commitThickness,
    error,
    filter,
    finishFilter,
    sizeFilter,
    colourFilter,
    collectionFilter,
    setColourFilter,
    setCollectionFilter,
    colours,
    collections,
    colour,
    collection,
    setColour,
    setCollection,
    query,
    sizes,
    formOpen,
    openAdd,
    closeForm,
    clearFilters,
    filtered,
    setFinishFilter,
    setSizeFilter,
    setQuery,
    finish,
    formRef,
    height,
    heightText,
    hint,
    marbles,
    mode,
    name,
    overhangMm,
    overhangText,
    profile,
    addProduct,
    remove,
    saved,
    saveProduct,
    pickFile,
    scan,
    scanned,
    sizeNote,
    blurNote,
    setFilter,
    setFinish,
    setHeightText,
    setName,
    setOverhangMm,
    setOverhangText,
    setProfile,
    setThicknessMm,
    setThicknessText,
    setWidthText,
    showSaved,
    shownImage,
    shownMarbles,
    sideNote,
    startEditProduct,
    stepOverhang,
    stepThickness,
    surfaces,
    thicknessMm,
    thicknessText,
    title,
    toggleSurface,
    width,
    widthText,
  } = useSellerConsole(props);
  // the drawer takes the focus when it opens, so Esc closes it and Tab stays in it
  const drawer = useRef<HTMLElement>(null);
  useEffect(() => {
    if (formOpen) drawer.current?.focus({ preventScroll: true });
  }, [formOpen]);

  return (
    <div className="shop">
      <aside className="panel shop-filters" aria-label="Filters">
        <div className="section-head">
          <h2>Filters</h2>
          {filtered && (
            <button type="button" className="ghost small" onClick={clearFilters}>
              Clear
            </button>
          )}
        </div>
        <h3>Section</h3>
        <Chips label="Filter by section" value={filter} options={FILTERS} onPick={setFilter} />
        <h3>Finish</h3>
        <Chips label="Filter by finish" value={finishFilter} onPick={setFinishFilter}
          options={[{ key: "all" as const, label: "All" }, ...FINISH_FILTERS]} />
        {colours.length > 0 && (
          <>
            <h3>Colour</h3>
            <Chips label="Filter by colour" value={colourFilter} onPick={setColourFilter}
              options={[{ key: "all", label: "All" }, ...colours.map((c) => ({ key: c, label: colourLabel(c) }))]} />
          </>
        )}
        {collections.length > 0 && (
          <>
            <h3>Collection</h3>
            <Chips label="Filter by collection" value={collectionFilter} onPick={setCollectionFilter}
              options={[{ key: "all", label: "All" }, ...collections.map((c) => ({ key: c, label: c }))]} />
          </>
        )}
        {sizes.length > 1 && (
          <>
            <h3>Size (mm)</h3>
            <Chips label="Filter by size" value={sizeFilter} onPick={setSizeFilter}
              options={[{ key: "all", label: "All" }, ...sizes.map((z) => ({ key: z, label: z }))]} />
          </>
        )}
        <p className="hint">A tile can be in more than one section; it is listed under each of them.</p>
      </aside>

      <div className="shop-main">
        <div className="shop-head">
          <h1>Explore our Products</h1>
          <p className="hint">Your catalog: the tiles sellers and customers try in a room.</p>
          <label className="shop-search">
            <SearchIcon />
            <input type="search" aria-label="Search products" placeholder="Search…" value={query}
              onChange={(e) => setQuery(e.target.value)} />
          </label>
        </div>
        {saved && (
          <p className="saved-note" role="status">
            <span>{saved.text}</span>
            <button type="button" className="ghost small" onClick={showSaved}>
              Show it
            </button>
          </p>
        )}
        {!formOpen && <ErrorNote message={error} />}
        <section aria-label="Catalog">
          <h2 className="catalog-head">Catalog ({filtered ? `${shownMarbles.length} of ${marbles.length}` : marbles.length})</h2>
          {shownMarbles.length === 0 && (
            <p className="hint">
              {marbles.length === 0 ? "Your catalog is empty. Press + to add your first tile." : "No tile matches these filters."}
            </p>
          )}
          <div className="catalog">
            {shownMarbles.map((m) => {
              const edge = edgeSummary(m);
              return (
                <figure key={m.id} id={cardId(m.id)} tabIndex={-1} className="card">
                  <DeleteCross label={`Delete ${m.name}`} onClick={() => void remove(m)} />
                  <img src={m.image_url} alt={m.name} loading="lazy" decoding="async" />
                  <figcaption>
                    <strong>{m.name}</strong>
                    <span>
                      {m.width_mm}×{m.height_mm} mm · {m.finish}
                    </span>
                    {edge && <span className="edge-note">{edge}</span>}
                    <span className="tags">{m.surfaces.map((s) => <em key={s} className="tag">{s}</em>)}</span>
                  </figcaption>
                  <div className="card-actions">
                    <button className="small" aria-label={`Edit ${m.name}`} onClick={() => startEditProduct(m)}>
                      Edit
                    </button>
                    <a className="button small" href={tileLink(m.id)} aria-label={`See ${m.name} in a room`}
                       title="See this tile in a room photo">
                      See it in a room
                    </a>
                  </div>
                </figure>
              );
            })}
          </div>
        </section>
      </div>

      {!formOpen && (
        <button type="button" className="fab" aria-label="Add a tile" title="Add a tile" onClick={openAdd}>
          <PlusIcon />
        </button>
      )}

      {formOpen && (
        <div className="drawer-backdrop">
          <aside ref={drawer} className="drawer" role="dialog" aria-modal="true" aria-label={title} tabIndex={-1}
            onKeyDown={(e) => {
              if (e.key === "Escape" && scan.step === "closed") closeForm();
            }}>
            <div className="drawer-head">
              <h2>{title}</h2>
              <button type="button" className="dialog-close" aria-label="Close" onClick={closeForm}>
                <CloseIcon />
              </button>
            </div>
      <form ref={formRef} className="shop-form" onSubmit={mode === "product" ? saveProduct : addProduct}>
          <p className="hint">{hint}</p>
          <label className="drop">
            {shownImage ? (
              // a scanned tile is shown at the size typed: what the server will store
              <img
                src={shownImage}
                alt="Selected tile"
                style={scanned && width && height ? { aspectRatio: `${width} / ${height}`, objectFit: "fill" } : undefined}
              />
            ) : (
              <span>Choose slab photo</span>
            )}
            {/* named on the input too: once a photo is shown, the label's own text is gone */}
            <PhotoInput aria-label="Choose slab photo" onFile={(chosen) => pickFile(chosen ?? null)} />
          </label>
          {scan.looking && (
            <p className="hint scan-status" role="status">
              Looking for the tile in the photo…
            </p>
          )}
          {scan.waiting && (
            <div className="scan-offer" role="status">
              <span>We found the tile in the photo.</span>
              <button type="button" className="small" onClick={scan.review}>
                Check its corners
              </button>
              <button type="button" className="ghost small" onClick={scan.dismiss}>
                Keep the whole photo
              </button>
            </div>
          )}
          <ErrorNote message={scan.offerError} />
          <button type="button" className="ghost small" onClick={scan.openCamera}>
            Scan with the camera
          </button>
          <label>
            Name
            <input value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. Statuario White" />
          </label>
          <div className="row">
            <label>
              Width (mm)
              <input type="number" inputMode="numeric" min={MIN_SIDE_MM} max={MAX_SIDE_MM} value={widthText}
                onChange={(e) => setWidthText(e.target.value)} />
            </label>
            <label>
              Height (mm)
              <input type="number" inputMode="numeric" min={MIN_SIDE_MM} max={MAX_SIDE_MM} value={heightText}
                onChange={(e) => setHeightText(e.target.value)} />
            </label>
          </div>
          {sideNote && <p className="hint warn">{sideNote}</p>}
          {sizeNote && <p className="hint warn">{sizeNote}</p>}
          {blurNote && <p className="hint warn">{blurNote}</p>}
          <label>
            Finish
            <select value={finish} onChange={(e) => setFinish(e.target.value as Finish)}>
              <option value="polished">Polished (glossy)</option>
              <option value="honed">Honed (satin)</option>
              <option value="matte">Matte</option>
            </select>
          </label>
          <div className="colour-picker">
          <span className="hint">Colour</span>
          <div className="colour-swatches" role="group" aria-label="Colour">
            {TILE_COLOURS.map((c) => (
              <button type="button" key={c.key} className="colour-swatch" aria-label={c.label} title={c.label}
                aria-pressed={colour === c.key} style={{ background: c.hex }}
                onClick={() => setColour(colour === c.key ? "" : c.key)} />
            ))}
          </div>
          <small className="hint">{colour ? colourLabel(colour) : "Not said: tap one to set it, tap it again to take it off."}</small>
        </div>
        <label>
          Collection
          <input list="collection-names" value={collection} maxLength={MAX_COLLECTION_CHARS}
            onChange={(e) => setCollection(e.target.value)} placeholder="e.g. Marble Collection (optional)" />
          <datalist id="collection-names">
            {collections.map((c) => <option key={c} value={c} />)}
          </datalist>
        </label>
        <div className="section-picker">
            <span className="hint">Offered for (one or more)</span>
            <div className="seg-buttons">
              {SURFACES.map((s) => (
                <button
                  type="button"
                  key={s}
                  className={surfaces.includes(s) ? "active" : ""}
                  onClick={() => toggleSurface(s)}
                >
                  {s}
                </button>
              ))}
            </div>
          </div>
          {surfaces.length === 0 && <p className="hint warn">A tile must be offered for at least one section.</p>}
          {surfaces.includes("countertop") && (
            <div className="edge-fields">
              <span className="hint">The slab's edge (how it reads in a room)</span>
              <div className="edge-measure-field">
                <label htmlFor="slab-thickness">Thickness (mm)</label>
                <div className="stepper">
                  <button
                    type="button"
                    onClick={() => stepThickness(-1)}
                    disabled={thicknessMm() <= MIN_THICKNESS_MM}
                    aria-label="Decrease thickness"
                    title="One millimetre thinner"
                  >
                    -1 mm
                  </button>
                  <input
                    id="slab-thickness"
                    type="number"
                    inputMode="decimal"
                    min={MIN_THICKNESS_MM}
                    max={MAX_THICKNESS_MM}
                    step={MM_INPUT_STEP}
                    value={thicknessText}
                    onChange={(e) => setThicknessText(e.target.value)}
                    onBlur={commitThickness}
                  />
                  <button
                    type="button"
                    onClick={() => stepThickness(1)}
                    disabled={thicknessMm() >= MAX_THICKNESS_MM}
                    aria-label="Increase thickness"
                    title="One millimetre thicker"
                  >
                    +1 mm
                  </button>
                </div>
                <div className="presets measure-presets" role="group" aria-label="Common thicknesses">
                  {THICKNESS_PRESETS.map((t) => (
                    <button
                      type="button"
                      key={t}
                      className={"small" + (thicknessMm() === t ? " active" : "")}
                      aria-pressed={thicknessMm() === t}
                      onClick={() => setThicknessMm(t)}
                    >
                      {t} mm
                    </button>
                  ))}
                </div>
                <small className="hint">
                  Between {MIN_THICKNESS_MM} and {MAX_THICKNESS_MM} mm. The buttons move 1 mm;
                  direct entry keeps fractional-millimetre precision.
                </small>
              </div>
              <div className="edge-measure-field">
                <label htmlFor="slab-overhang">Overhang (mm)</label>
                <div className="stepper">
                  <button
                    type="button"
                    onClick={() => stepOverhang(-1)}
                    disabled={overhangMm() <= MIN_OVERHANG_MM}
                    aria-label="Decrease overhang"
                    title="One millimetre less overhang"
                  >
                    -1 mm
                  </button>
                  <input
                    id="slab-overhang"
                    type="number"
                    inputMode="decimal"
                    min={MIN_OVERHANG_MM}
                    max={MAX_OVERHANG_MM}
                    step={MM_INPUT_STEP}
                    value={overhangText}
                    onChange={(e) => setOverhangText(e.target.value)}
                    onBlur={commitOverhang}
                  />
                  <button
                    type="button"
                    onClick={() => stepOverhang(1)}
                    disabled={overhangMm() >= MAX_OVERHANG_MM}
                    aria-label="Increase overhang"
                    title="One millimetre more overhang"
                  >
                    +1 mm
                  </button>
                </div>
                <div className="presets measure-presets" role="group" aria-label="Common overhangs">
                  {OVERHANG_PRESETS.map((o) => (
                    <button
                      type="button"
                      key={o}
                      className={"small" + (overhangMm() === o ? " active" : "")}
                      aria-pressed={overhangMm() === o}
                      onClick={() => setOverhangMm(o)}
                    >
                      {o} mm
                    </button>
                  ))}
                </div>
                <small className="hint">
                  How far the slab reaches over its base, from {MIN_OVERHANG_MM} to {MAX_OVERHANG_MM} mm.
                </small>
              </div>
              <label>
                Edge
                <select value={profile} onChange={(e) => setProfile(e.target.value as EdgeProfile)}>
                  {EDGE_PROFILES.map((p) => (
                    <option key={p.value} value={p.value}>{p.label}</option>
                  ))}
                </select>
              </label>
              <EdgeProfilePreview thicknessMm={thicknessMm()} overhangMm={overhangMm()} profile={profile} />
            </div>
          )}
          <ErrorNote message={error} />
          <div className="shop-actions">
            <button className="primary" disabled={!canSave || busy}>
              {busy ? "Saving…" : mode === "product" ? "Save changes" : "Add to catalog"}
            </button>
            <button className="ghost" type="button" disabled={busy} onClick={closeForm}>
              Cancel
            </button>
          </div>
        </form>
            </aside>
        </div>
      )}
      <TileScanner scan={scan} />
    </div>
  );
}
