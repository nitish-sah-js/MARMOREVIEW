# The tile scan: acceptance (2026-12-02)

What the tile scan (`pipeline/tilequad.py`, `api/tilescan.py`, `components/TileScanner.tsx`)
did on real images, in a real browser and on the Android emulator. The plan is
`docs/superpowers/plans/2026-12-02-tile-scan.md`.

## The images

No real phone photo of a tile lying on a table was on this machine. The set is the next best:
**real slab photos** (from the dev catalogue) placed at an angle into **real room photos**,
with a soft contact shadow, a lens-like anti-aliased edge and sensor noise, plus four real
slab photos shown alone (the "the photo is already the tile" case). The true corners are known,
so the error is measured, not judged.

## Finding the tile (SAM 2, GPU, after warm-up)

| Case | Found | Worst corner error | Edge blur (px) | Time |
|---|---|---|---|---|
| angled on a table | ✅ | 1.8 px | 0.93 | 431 ms (first call) |
| angled, other slab, other room | ✅ | 1.9 px | 2.06 | 115 ms |
| steep angle | ✅ | 2.5 px | 0.70 | 91 ms |
| small in the frame | ✅ | 1.0 px | 0.85 | 92 ms |
| pale slab, pale room | ✅ | 2.3 px | 2.04 | 117 ms |
| blurred (sigma 2.5) | ✅ | 4.2 px | 5.80 ⚠️ warned | 98 ms |
| blurred (sigma 4) | ❌ the centre motif | 338 px | 8.06 ⚠️ warned | 88 ms |
| 3 slab photos alone | whole photo ✅ | – | – | 73–81 ms |
| 1 slab photo alone (a patterned tile) | ❌ the centre motif | – | 3.26 | 78 ms |

The classic fallback (no SAM) found 4 of the 7 placed tiles (0.8–5.3 px), took 1–4 s, and
left every slab photo alone whole.

## What the real images changed (each pinned by a test in `test_tilequad.py`)

- **A pattern on the tile is a quadrilateral too.** The first rule took the candidate most
  like a quadrilateral, and a printed diamond motif beat SAM's mask of the whole tile. Now the
  largest quadrilateral wins (`test_a_patterned_tile_is_found_whole_not_its_centre_motif`).
- **`MIN_FILL` 0.88 → 0.95.** SAM's mask of the real tile agreed with its quadrilateral at
  0.992–0.998; its masks of the tile with the table around it at 0.71–0.89.
- **Blur is the edge's steepest slope, not its 10 %–90 % spread.** Veins on the tile and a
  busy table read every sharp photo as 4–6 px blurred. With the slope, sharp photos read
  0.7–2.1 px and blurred ones 5.8–8.1, so `BLUR_WARN_PX` is 4.0
  (`test_a_sharp_edge_between_two_textures_reads_sharp`).

## In a real browser (Chrome on the PC, `#seller`, signed in as a seller)

- A photo of a slab on a table: the scanner opened by itself with the corners on the tile; a
  corner dragged with the mouse moved and came back; *Use this tile* showed the tile cut out in
  the form; *Add to catalog* stored **985 × 492 px**, exactly 2 : 1 for the typed
  1200 × 600 mm, with none of the room in it. The size note correctly said the photo looked
  1.3 : 1 (the composite squeezed a square slab).
- A slab photo with no background: nothing opened, and it was stored whole (1254 × 1254),
  as before the scan existed.
- No console errors.

## On the Android emulator (Pixel 8 image, Android 15, Chrome)

Set up with `avdmanager create avd -n mv_phone -d pixel_8 -k "system-images;android-35;google_apis_playstore;x86_64"`,
started with `-camera-back virtualscene`, and `adb reverse tcp:8010 tcp:8010`.

- `http://localhost:8010/#seller`: *Scan with the camera* asked for the camera (Chrome, then
  Android), the live picture showed, *Take photo* led to the corners. The virtual room has no
  tile in it, so "We could not find the tile's edges" was the right answer.
- **Found here and fixed:** the emulator's `ImageCapture.takePhoto()` gave a **176 × 144**
  still with coloured bands while the video was 1280 × 960. The camera now asks for its largest
  photo size and keeps the larger of the still and the video frame (`useCamera.largerPhoto`,
  tested). After the fix the photo was stored at **1280 × 960**.
- `http://10.0.2.2:8010/#seller` (plain http, not localhost): the scanner said the camera
  cannot open there and offered *Choose a photo*; *Take photo* was disabled.

## Not checked

- **A real phone's camera.** Only the emulator's virtual camera was used, so the live outline
  was never seen following a real tile, and a real phone's still resolution is unmeasured.
- **A real photo of a tile on a table.** The placed slabs above are real stone on real rooms,
  but placed by a homography, not photographed.
- iPhone Safari (no `ImageCapture`: the video frame is used).
- The scanned tile laid in a room view: the render path is unchanged and its reference images
  match, but no scanned tile was composed into a room here.

## Known limits

- A **patterned tile photographed blurred** (sigma 4): SAM offered no mask of the whole tile,
  so the motif was found. The blur warning shows, and the seller drags the corners.
- A **product photo of a patterned tile** (no background): the scanner opens around the motif.
  The seller sees it and presses *Whole photo* or *Use the photo as it is*.
