# Countertop fixes: real rooms, before and after

Made by `backend/scripts/countertop_acceptance.py` (the numbers are in `report.md`).
Each room was scanned again **in memory** by today's code (from the photo, with the
label model's classes). Nothing in the storage was changed, and the stored scans
are still the old ones until `scripts/rescan_rooms.py --run` is run.

Product on the countertops: `7f0a593966174ef3` (the light blue marble).

| Folder | Room | What to look at |
|---|---|---|
| `2338309024494f37` | brick L-kitchen | `1_before_after`: the right arm was bare, now tiled. `2_thickness_overhang`, `3_profiles`: the slab's settings |
| `3db6ad3c365d40de` | concrete L-kitchen (an arm coming towards the camera) | the whole L tiled, with a face on each visible edge |
| `080dd2f62da3409a` | bathroom (basin, toilet) | before: marble on the toilet lid and the basin. After: none |
| `e634ed92f84343e5` | bathroom (toilet) | before: marble on the cistern. After: none |
| `0aec7bdf2b774156` | bathroom | the same |

The files in each folder:
- `1_before_after.jpg`: the photo, the stored (old) scan, the scan made today.
- `2_thickness_overhang.jpg`: 20 mm (default), 40 mm, 60 mm, and a 40 mm overhang.
- `3_profiles.jpg`: square, bevel, half bullnose, full bullnose (all 40 mm).
- `full_*.jpg`: each setting, full size.

What the settings mean:
- **Thickness:** the face is exactly that thick. A slab thinner than the photo's own
  edge sits on the platform: the old edge shows below it, in the slab's shadow.
- **Overhang:** 20 mm is the photo's own front edge. More moves the slab's front out,
  and the top fills the strip in front of the old edge. Less keeps the edge and only
  shortens the shadow (the photo cannot show what is under the old edge).
- **Eased:** about 1 px on a real photo. It is honestly almost the same as square;
  the bevel and both bullnoses are the visible choices.
