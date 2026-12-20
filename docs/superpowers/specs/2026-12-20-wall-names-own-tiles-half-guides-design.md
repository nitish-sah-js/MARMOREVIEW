# Room view: wall names on hover, a tile per wall, half guides

Date: 2026-12-20. Status: approved by Nitish on 2026-12-20.

## Intent

A seller stands beside a customer with the room on screen. They need to know which wall is
"Wall 1" and which is "Wall 2", give each wall its own tile, and cut a wall in half without
guessing where the middle is.

**Asked for by Nitish:** the name and highlight on hovering the photo *and* the buttons, only to
know which wall is which; a separate tile for each wall picked by its button; faint dotted half
lines, up-down and across, while splitting. Everything marked *(call)* is a proposal made here.

**Not goals:** clicking a wall in the photo to select it; hover names on phones; names in the
downloaded picture; any change to the scan.

**It has failed if** the before/after slider gets harder to use, giving Wall 2 a tile takes
Wall 1's away, or an old room link stops opening.

## Approaches

- **Names:** hover on the photo only; hover on the photo and the buttons (**picked by Nitish**: the
  confusion starts from either side); names always on the photo (covers the room the customer judges).
- **A tile per wall:** one tile choice per wall (**this one**). Using splits for it was rejected: a
  split cuts one wall, and the two would mix. The server already draws several wall layers.
- **Half lines:** guides in the split editor (**this one**). A "split in half" button was not asked for.

## 1. Wall names on hover

- Mouse over the photo: the surface under it gets a light tint, a thin outline and its name. It
  clears when the mouse leaves.
- Mouse over (or keyboard focus on) a button in the panel: that surface lights up the same way.
  "All walls" lights up every wall, each with its name. *(call)*
- Names are the buttons' own (`surfaceTargets`): a clad object is one piece ("Box 1"), a
  countertop's front edges belong to their countertop. The floor is named too. *(call)*
- Where surfaces overlap, the one drawn last wins: floor, walls, boxes, countertops.
- Works on both sides of the slider, in full screen, and on the bare photo with no tile laid. Off
  while the slider is dragged, in the split editor, and for touch.
- Built from the surface images the scan already saved (`/files/scans/<room>/<id>.png`), read again
  when the scan changes. Until they have loaded, or if one fails, there is no highlight and no error.

## 2. A tile per wall

- The buttons only **select**. The picture does not change until a tile is picked. (Today,
  pressing "Wall 2" moves the tile there and leaves Wall 1 bare.)
- "Wall 1" selected: a picked tile, its pattern, direction and grout, and "Remove" change Wall 1 only.
- "All walls" selected: a picked tile goes on every wall and replaces the separate ones. "Remove"
  clears every wall. Pattern, direction and grout change on every wall; each keeps its tile. *(call)*
- With "All walls" selected and different tiles laid, no tile is marked as chosen. *(call)*
- A wall added later by hand takes the "All walls" tile, if there is one. A removed wall's own tile
  goes with it, and the other walls keep theirs.
- Countertops work the same way, slab edge included. The floor is one surface.
- The buttons show as soon as a room has two or more walls, also before any tile is laid. *(call)*
- A split wall's parts without a tile of their own take **that wall's** tile.
- The room link keeps every wall's choice, bare walls included. Old links open as they do now.
- Server: `ComposeIn.layers` allows 20 layers instead of 3. The browser sends walls that share a
  tile and look as one layer. Each surface may still appear only once. No table changes.

## 3. Half guides while splitting

- In the split editor's Draw tool, two faint thin dotted lines cross the surface: its middle
  up-down and its middle across.
- The middle is measured along the wall's own directions (its saved quad), over the part of the
  wall that is visible, so the lines follow the slant. They are drawn only on the surface.
- A line drawn or dragged nearly parallel to a guide and close to it snaps onto it: an exact half.
  Further away it stays where it was drawn. *(call)*
- The guides stay the whole wall's middle after a first line is added. They are never saved and
  are not in the result picture.

## Constraints

- Browser layers hold (`layers.test.ts`): maths in `lib/`, state in `hooks/`, no API calls in
  `components/`; no page over 500 lines.
- The pixel reference images must not change.
- New modules are added to `docs/PROJECT.md`; `CLAUDE.md` is corrected where it says "at most three layers".
- No commits (Nitish's standing rule).

## How we know it works

- Tests: which surface is under a point (overlap, box, countertop edge); hover on the photo and on a
  button; the slider still drags; a tile on Wall 2 leaves Wall 1's; "All walls" replaces; remove one;
  old and new links; the middle of a slanted wall; a near line snaps and a far one does not; the
  server takes five layers and still refuses a surface listed twice.
- In a real browser, on a real scanned room with two walls: hover both, lay two different tiles,
  reload the link, split a wall on the guide. This click-through is part of done.

## Left to the builder

Colours and opacity of the tint and guides (readable on light and dark tiles), where the name sits
on the surface, the snap distance, module names.
