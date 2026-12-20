# Wall names, a tile per wall, half guides: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** In the room view, hovering a wall (or its button) names it, each wall takes its own tile, and the split editor shows the wall's two middles.

**Architecture:** Pure logic in `frontend/src/lib/` (which tile is on which surface; which surface is under a point; the half lines), one loading hook, one overlay component; `useRoomView` and `RoomView` are rewired to them. The server only accepts more layers.

**Tech stack:** React 18 + TypeScript, vitest; FastAPI + pytest.

**Spec:** `docs/superpowers/specs/2026-12-20-wall-names-own-tiles-half-guides-design.md`

## Global constraints

- `components/` and `pages/` make no API calls; `lib/` has no React; no page over 500 lines (`layers.test.ts`).
- Render reference images do not change. No table changes.
- **No git commit and no branch** (Nitish's standing rule): every "commit" step is dropped, the work stays in the working tree.
- Old room links (`#room=…&layers=[{k,p,t,l,e}]`) open as they did.

## Review focus

1. A new photo is uploaded while walls have separate tiles: the old room's "Wall 2" choice must not land on the new room's Wall 2 (Task 1, `forNewRoom`).
2. "All walls" holds a tile and every wall was then cleared one by one: the room counts as empty (Reset, dots, link) (Task 1).
3. A link names a wall the room no longer has: it opens, and that entry does nothing (Task 2).
4. A button is hovered and then disappears (section changed): nothing stays lit (Task 4).
5. A guide on a surface seen almost edge-on, or a mask with stray specks: no guide shooting off, no wrong middle (Task 5).

---

### Task 1: Which tile is on which surface

**Files:** create `frontend/src/lib/surfaceTiles.ts`; test `frontend/src/__tests__/surfaceTiles.test.ts`.

**Produces:**

```ts
interface Laid { product: Marble; look: Look; edge?: EdgeSettings }
/** own[target] === null: that surface is bare although `all` has a tile */
interface KindTiles { all: Laid | null; own: Record<string, Laid | null> }
type RoomTiles = Partial<Record<Kind, KindTiles>>;
tileOn(t: KindTiles | undefined, target: string): Laid | null          // "all" -> t.all
overview(t, targets: string[]): { laid: Laid | null; mixed: boolean }  // for "All walls"; no targets: t.all, else the first own
layTile(t, at: string, laid: Laid): KindTiles                          // at "all" clears every own
changeTile(t, at, patch: Partial<Laid>): KindTiles | undefined         // at "all": `all` and every laid own
takeOff(t, at, targets: string[]): KindTiles | undefined               // undefined when no target keeps a tile
keepTargets(t, targets: string[]): KindTiles | undefined               // drops own tiles of surfaces that are gone
forNewRoom(tiles: RoomTiles): RoomTiles                                // { all: all ?? first laid own, own: {} }
composeLayersOf(surfaces: ScanSurface[], tiles: RoomTiles): ComposeLayer[]
```

`mixed` is true when the targets' products differ, or some are bare and some are not.
`composeLayersOf`: kinds in the order floor, wall, countertop; inside a kind one layer per distinct
(product, look, edge), surface ids in scan order; `edge` only on countertops.

- [ ] Write tests: Wall 2's tile leaves Wall 1's; a tile on "all" replaces the separate ones; a grout change at "all" keeps each wall's product; a change on one wall leaves `all`; one wall taken off with `all` laid leaves the others; taking the last one off returns `undefined`; `keepTargets`; `forNewRoom`; two walls with the same tile and look make one layer, different ones two; a box's faces go in one layer; a countertop layer carries its edge, a wall never.
- [ ] Run `npm run test -- src/__tests__/surfaceTiles.test.ts`: fails (no module). Implement. Passes.

### Task 2: The room view lays a tile per wall

**Files:** modify `frontend/src/lib/restore.ts`, `hooks/useRoomView.ts`, `pages/RoomView.tsx`, `components/RoomBar.tsx`, `components/TilePanel.tsx`, `backend/app/schemas.py:77-78`; tests `restore.test.ts`, `fixChooser.test.tsx`, new `wallTiles.test.tsx`, `backend/tests/test_api.py`.

**Consumes:** Task 1. **Produces:** `restoreTiles(products, layers): RoomTiles` and `storeTiles(tiles): StoredLayer[]` in `restore.ts` (a bare surface is `{k, p: "", t}`; `StoredLayer.l` optional); from `useRoomView`: `at` (selected target, `"all"` when the selected one is gone), `selectTarget(id)`, `active: Laid | null`, `mixed: boolean`, `laidKinds: Kind[]`, `changeTile(patch)`, `removeTile()`.

- [ ] Server test first: `test_compose_takes_a_layer_per_wall` (five layers -> not 422; a surface in two layers -> 400; 21 layers -> 422). Fails at 422. `max_length=20`. Passes.
- [ ] `restore.test.ts`: `restoreTiles` replaces `restoreLayers` with the same cases; plus several walls and a bare one round-trip through `storeTiles`. Fails, implement, passes.
- [ ] `wallTiles.test.tsx`, through `RoomView` with two walls, two tiles and the requests mocked as in `fixChooser.test.tsx`: pressing "Wall 2" sends no compose; a tile then picked composes Wall 1 with the old and Wall 2 with the new tile; "All walls" then a tile composes one layer; "Remove the wall tile" on Wall 2 leaves Wall 1; the buttons show with no tile laid; the link holds both; a new room forgets the separate tiles; a link naming a missing wall opens. Fails, implement, passes.
- [ ] An old link with one `t: "wall-2"` entry opens with Wall 2 selected, as today. `fixChooser.test.tsx`'s "puts the tile on the walls that are left" becomes "a removed wall's own tile goes with it" (the spec's rule).
- [ ] With "All walls" selected and `mixed`: no tile marked, no "tile laid" card, RoomBar says "Different tiles", Grout stays enabled.

### Task 3: Which surface is under the pointer

**Files:** create `frontend/src/lib/surfaceMap.ts`; test `surfaceMap.test.ts`.

**Produces:**

```ts
interface Piece { id: string; label: string; surfaceIds: string[] }   // id = the button's target id
piecesOf(surfaces: ScanSurface[]): Piece[]                            // draw order: floor, walls, boxes, countertops (with their -edge faces)
interface SurfaceMap { width: number; height: number; pieces: Piece[]; index: Int16Array; spots: ([number, number] | null)[] }
buildSurfaceMap(pieces, masks: Map<string, Uint8Array>, width, height): SurfaceMap  // later pieces win; mask >= 128
pieceAt(map, fx: number, fy: number): string | null                   // fractions of the picture
highlightPixels(map, ids: string[]): Uint8ClampedArray                // RGBA: tint inside, outline at the border
```

`spots[i]`: where the name goes, as fractions, always on the piece itself (its centre, else the piece's nearest pixel); null when nothing of it shows.

- [ ] Tests: order and names; a box over a wall wins; a countertop's edge is its countertop; outside is null, also at fractions 1 and beyond; an L-shaped piece's spot is on it; a missing mask leaves that piece out; only the asked pieces are painted. Fails, implement, passes.

### Task 4: The highlight on screen

**Files:** create `hooks/useSurfaceMap.ts` (`useSurfaceMap(room: Room | null, version: number, enabled: boolean): SurfaceMap | null`), `components/SurfaceHover.tsx` (`{ map, pointed: string[] | null, children }`); modify `SurfaceChips.tsx` (`onPoint?: (id: string | null) => void`), `RoomView.tsx`, `room.css`; test `surfaceHover.test.tsx`.

- `useSurfaceMap` loads `/files/scans/<room>/<id>.png?v=<version>` scaled to at most 900 px on the long side; not on a device that says it has no hover; a file that fails leaves its piece out.
- `SurfaceHover` wraps the picture (`BeforeAfter` or the bare photo). Mouse only; nothing while a button is held; the overlay takes no pointer events. `pointed` (from the buttons) wins over the photo.
- [ ] Tests: mouse over Wall 2 shows "Wall 2", leaving clears it; touch shows nothing; pressed shows nothing and the slider still moves; `pointed` with two ids shows both names; hovering a chip reports its id and leaving reports null; the chip going away clears it (RoomView). Fails, implement, passes.

### Task 5: The half guides

**Files:** create `frontend/src/lib/halfLines.ts`; modify `SplitEditor.tsx` (prop `plane?: { quad: Pt[]; width_mm: number; height_mm: number }`), `SplitPanel.tsx` (hint), `RoomView.tsx`; tests `halfLines.test.ts`, `splitEditorGestures.test.tsx`.

**Produces:**

```ts
halfLines(mask: ArrayLike<number>, width, height, quad, widthMm, heightMm): SplitLine[]  // up-down, across; a guide that cannot be placed is left out
runsOnMask(line: SplitLine, mask, width, height): [Pt, Pt][]
snapToHalf(line: SplitLine, halves: SplitLine[], tolPx: number, maxDeg = 6): SplitLine
```

Middle = half-way between the extremes of the visible pixels in plane mm, the outermost 0.2 % trimmed at each end (specks); pixels beyond the plane's horizon are skipped. `snapToHalf`: direction within `maxDeg` and the line's middle within `tolPx` of the guide: both ends are projected onto it. Tolerance 12 screen px for a mouse, 20 for a finger.

- [ ] Tests: a straight-on wall gives its middles; on a slanted quad the middle is the plane's, not the picture's; a speck does not move it; a quad whose horizon crosses the mask gives finite lines or none; near and parallel snaps exactly, far or turned does not; runs skip a hole. In the editor: a line drawn 5 px off the middle is added on it, one 20 px off stays. Fails, implement, passes.

### Task 6: Prove it, and write it down

- [ ] `cd frontend && npm run build && npm run test`; backend suite; `test_project_doc.py`; `graphify update .`.
- [ ] Update `CLAUDE.md` (room view, layer limit, split editor) and `README.md` where they describe these.
- [ ] Real browser, real scanned room with two or more walls: hover photo and buttons, two tiles, reload the link, split on the guide. Screenshots looked at.
- [ ] Fresh reviewer over the whole diff; fix what matters, test first.
