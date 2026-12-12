import { type EdgeProfile, type Finish } from "../api";
import { EdgeProfilePreview, edgeSummary } from "../components/EdgeProfilePreview";
import { ProfilePanel } from "../components/ProfilePanel";
import { tileLink } from "../lib/restore";
import { EDGE_PROFILES } from "../lib/edgeProfiles";
import { DeleteCross } from "../components/DeleteCross";
import { cardId, useSellerConsole, SURFACES, MIN_SIDE_MM, MAX_SIDE_MM, OVERHANG_PRESETS, MIN_THICKNESS_MM, MAX_THICKNESS_MM, MIN_OVERHANG_MM, MAX_OVERHANG_MM, MM_INPUT_STEP, THICKNESS_PRESETS, FILTERS, type Props } from "../hooks/useSellerConsole";
import { ErrorNote } from "../components/ErrorNote";
import { PhotoInput } from "../components/PhotoInput";
import { TileScanner } from "../components/TileScanner";

/** Seller side (at #seller): the seller's own catalogue and their own tile library.
 *  Nobody else sees them - not another seller, not a visitor. */
export function SellerConsole(props: Props) {
  const {
    busy,
    canSave,
    commitOverhang,
    commitThickness,
    error,
    filter,
    finish,
    formRef,
    height,
    heightText,
    hint,
    history,
    marbles,
    mode,
    name,
    overhangMm,
    overhangText,
    profile,
    publish,
    publishSaved,
    remove,
    removeHistory,
    removeTile,
    resetForm,
    saved,
    saveEdit,
    saveProduct,
    saveToLibrary,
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
    showHistory,
    showSaved,
    shownImage,
    shownMarbles,
    shownTiles,
    sideNote,
    startEdit,
    startEditProduct,
    startPublish,
    stepOverhang,
    stepThickness,
    surfaces,
    thicknessMm,
    thicknessText,
    tiles,
    title,
    toggleHistory,
    toggleSurface,
    width,
    widthText,
  } = useSellerConsole(props);

  return (
    <div className="shop">
      <form
        ref={formRef}
        className="panel shop-form"
        onSubmit={mode === "edit" ? saveEdit : mode === "publish" ? publishSaved : mode === "product" ? saveProduct : publish}
      >
        <h2>{title}</h2>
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
          <PhotoInput aria-label="Choose slab photo" onFile={(chosen) => pickFile(chosen ?? null)} disabled={mode === "publish"} />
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
        {mode !== "publish" && (
          <button type="button" className="ghost small" onClick={scan.openCamera}>
            Scan with the camera
          </button>
        )}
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
        {mode === "add" ? (
          <div className="shop-actions">
            <button className="primary" disabled={!canSave || busy}>
              {busy ? "Saving…" : "Add to catalog"}
            </button>
            <button className="ghost" type="button" disabled={!canSave || busy} onClick={saveToLibrary}>
              Save to my tiles
            </button>
          </div>
        ) : (
          <div className="shop-actions">
            <button className="primary" disabled={!canSave || busy}>
              {busy ? "Saving…" : mode === "edit" ? "Save changes" : mode === "product" ? "Save changes" : "Add to catalog"}
            </button>
            <button className="ghost" type="button" disabled={busy} onClick={resetForm}>
              Cancel
            </button>
          </div>
        )}
        {saved && (
          <p className="saved-note" role="status">
            <span>{saved.text}</span>
            <button type="button" className="ghost small" onClick={showSaved}>
              Show it
            </button>
          </p>
        )}
      </form>

      <div className="shop-side">
        <section className="panel">
          <div className="section-head">
            <h2>Section</h2>
          </div>
          <div className="kind-tabs" aria-label="Filter by section">
            {FILTERS.map((f) => (
              <button key={f.key} className={filter === f.key ? "active" : ""} onClick={() => setFilter(f.key)}>
                {f.label}
              </button>
            ))}
          </div>
          <p className="hint">A tile can be in more than one section; it is listed under each of them.</p>
        </section>

        <section className="panel">
          <h2>My tiles ({filter === "all" ? tiles.length : `${shownTiles.length} of ${tiles.length}`})</h2>
          <p className="hint">Kept here for the shop: publish one to the catalog when you want the customers to see it.</p>
          {shownTiles.length === 0 && <p className="hint">No saved tiles here.</p>}
          <div className="catalog">
            {shownTiles.map((t) => {
              const edge = edgeSummary(t);
              return (
                <figure key={t.id} id={cardId("tiles", t.id)} tabIndex={-1} className="card">
                  <DeleteCross label={`Forget ${t.name}`} onClick={() => void removeTile(t)} />
                  <img src={t.image_url} alt={t.name} loading="lazy" decoding="async" />
                  <figcaption>
                    <strong>{t.name}</strong>
                    <span>
                      {t.width_mm}×{t.height_mm} mm · {t.finish}
                    </span>
                    {edge && <span className="edge-note">{edge}</span>}
                    <span className="tags">{t.surfaces.map((s) => <em key={s} className="tag">{s}</em>)}</span>
                  </figcaption>
                  <div className="card-actions">
                    <button className="small" aria-label={`Add ${t.name} to the catalog`} onClick={() => startPublish(t)}>
                      Add to catalog…
                    </button>
                    <button className="ghost small" aria-label={`Edit ${t.name}`} onClick={() => startEdit(t)}>
                      Edit
                    </button>
                  </div>
                </figure>
              );
            })}
          </div>
        </section>

        <section className="panel">
          <h2>Catalog ({filter === "all" ? marbles.length : `${shownMarbles.length} of ${marbles.length}`})</h2>
          {shownMarbles.length === 0 && <p className="hint">No tiles in the catalog here.</p>}
          <div className="catalog">
            {shownMarbles.map((m) => {
              const edge = edgeSummary(m);
              return (
                <figure key={m.id} id={cardId("catalog", m.id)} tabIndex={-1} className="card">
                  <DeleteCross label={`Delete ${m.name}`} onClick={() => void remove(m)} />
                  <img src={m.image_url} alt={m.name} loading="lazy" decoding="async" />
                  <figcaption>
                    <strong>{m.name}</strong>
                    <span>
                      {m.width_mm}×{m.height_mm} mm · {m.finish}
                    </span>
                    {edge && <span className="edge-note">{edge}</span>}
                    <span className="tags">{m.surfaces.map((s) => <em key={s} className="tag">{s}</em>)}</span>
                    {m.source === "customer" && <span className="badge">Customer upload</span>}
                  </figcaption>
                  <div className="card-actions">
                    {m.source === "seller" && (
                      <button className="small" aria-label={`Edit ${m.name}`} onClick={() => startEditProduct(m)}>
                        Edit
                      </button>
                    )}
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

        <section className="panel">
          <div className="section-head">
            <h2>History</h2>
            <button className="ghost small" onClick={toggleHistory}>
              {showHistory ? "Hide history" : "Show history"}
            </button>
          </div>
          <p className="hint">What the shop changed on its photos, newest first.</p>
          {showHistory && (
            <>
              {history.length === 0 && <p className="hint">Nothing yet.</p>}
              <ul className="history">
                {history.map((h) => (
                  <li key={h.id}>
                    {h.image_url ? (
                      <img src={h.image_url} alt="" loading="lazy" decoding="async" />
                    ) : (
                      <span className="history-mark" aria-hidden="true" />
                    )}
                    <div>
                      <strong>{h.what}</strong>
                      <span className="hint">{new Date(h.at).toLocaleString()}</span>
                    </div>
                    <DeleteCross label={`Delete the history line: ${h.what}`} onClick={() => void removeHistory(h)} />
                  </li>
                ))}
              </ul>
            </>
          )}
        </section>

        {/* folded: on a phone it sat between the form and the lists, password fields and all */}
        <details className="panel account-panel">
          <summary>
            <h2>Your account</h2>
          </summary>
          <ProfilePanel />
        </details>
      </div>
      <TileScanner scan={scan} />
    </div>
  );
}
