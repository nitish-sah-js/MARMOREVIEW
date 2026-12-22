# Model check: the label model's surfaces against ours (admin only)

**Goal.** In the room view the admin can switch on *Model check*. Hovering a part of the photo
picks a kind (floor, wall, countertop) and paints, over the whole photo:

- **light orange**: what the label model called that kind,
- **light blue**: what our scan finally tiles as that kind (the room as it is drawn),
- **orange and blue stripes**: where both agree.

A panel gives the exact numbers per kind, at the photo's full size: the model's pixels, ours,
both, model only, ours only (each as a share of the photo), how much of the model's area we kept,
and the IoU. Under the mouse it names the model's own class there ("cabinet -> object").

## What each side is

- **The model**: `classes.png` (the model's class per pixel, constrained to its code, kept since
  scan version 3) folded to codes with `labels.class_lut` and the model's class names (read from
  the model's `config.json` in the local cache, no weights). An older scan without
  `classes.png` falls back to `labels.png` (the scan's labels after its own relabelling) and the
  answer says so (`source: "scan-labels"`).
- **Ours**: every surface laid, as the room view draws them (`drawing.drawn_room`'s outlines,
  the same map as the hover's `surface-map`), at full size. A countertop's front face
  (`counter_edge`) counts as countertop; a clad box's faces count as wall.

## Steps

1. **Backend, `services/drawing.py`**: lift the body of `surface_map` into `seen_places(...)`
   (per pixel the place + 1 of the surface seen, at a given scale); `surface_map` keeps its
   answer byte for byte.
2. **Backend, `services/label_check.py`** (new): `model_codes(room_id, scan)` -> (codes,
   classes, names, source); `stats(model_codes, our_kinds)` -> numbers per kind; `check(room,
   scan, ...)` -> the JSON with a small PNG (900 px long side) of the class ids and the class
   names / codes table.
3. **Backend, `api/admin_rooms.py`**: `GET /api/admin/rooms/{room_id}/label-check`
   (`require_admin`, 409 without a scan). Refresh the routes fixture.
4. **Tests** (`tests/test_label_check.py`): the numbers on a hand-made case, the fallback to
   `labels.png`, the route refuses a seller and a visitor, answers 409 without a scan;
   `surface_map` unchanged (the existing tests).
5. **Frontend**: `api/admin.ts` `labelCheck`; `lib/labelCheck.ts` (pure: decode, kind at a
   point, the overlay's pixels, number formats) with `__tests__/labelCheck.test.ts`;
   `hooks/useLabelCheck.ts` (fetch when switched on, per room and scan version);
   `components/LabelCheck.tsx` (the overlay + the panel; it replaces `SurfaceHover` while on);
   a *Model check* switch in the room view's Menu, admin only.
6. **Check**: backend tests, `npm run build`, `npm run test`, then a real room in headless Edge
   (screenshot with the overlay on).

Not in scope: training anything, changing the scan.
