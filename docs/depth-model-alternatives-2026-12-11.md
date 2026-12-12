# Replacing MoGe-2: licence-checked shortlist (2026-12-11)

On 2026-12-11 MoGe-2's weights moved to `microsoft/moge-2-vitl-normal` under CC BY-NC-SA 4.0
(non-commercial). The app still loads the MIT-era commit `cb0e8bb` (`depth.DEFAULT_MOGE_REVISION`),
which remains downloadable. Whether that MIT grant covers continued commercial use is a question
for a lawyer.

A replacement must give a metric point map (or metric depth plus intrinsics to unproject it),
take a known focal from EXIF, run on indoor rooms, and fit beside three other models on a 6 GB GPU.

The licences were read on the model cards and repos on 2026-12-11. The weight licence tags of the
four checkpoints marked ✓ were re-checked through the Hugging Face API. None of this is legal advice.

| Model | Weights | Metric | Intrinsics | Size | Verdict |
|---|---|---|---|---|---|
| `depth-anything/DA3METRIC-LARGE` ✓ | Apache-2.0 | metric depth: `focal * out / 300` | estimate not documented; EXIF focal goes in the formula | 0.35B | **best fit** |
| `facebook/map-anything-apache` ✓ | Apache-2.0 | metric point map | estimates them (0.39° on ScanNet++), or takes known ones | 1.23B | usable; weak indoor scale (ScanNet rel. 27.8 vs MoGe-2 10.6), needs CPU parking |
| `depth-anything/Depth-Anything-V2-Metric-Hypersim-Small` ✓ | Apache-2.0 | metric depth | none; needs our focal | 25M | cheap fallback |
| `depth-anything/DA3-BASE` / `-SMALL` | Apache-2.0 | relative only | any-view models estimate them | 0.12B / 0.08B | possible focal estimator beside DA3METRIC (untested) |
| DA3 LARGE / GIANT / NESTED ✓ (LARGE) | CC BY-NC 4.0 | | | | not usable |
| MoGe-1 `Ruicheng/moge-vitl` | MIT tag, contradicted by Microsoft's README | relative only | | | unclear, and not metric |
| MoGe-2 / MoGe-3 (microsoft/*) | CC BY-NC-SA 4.0 | | | | not usable |
| Apple Depth Pro | research only | | | | not usable |
| UniDepth v2 | repo CC BY-NC 4.0 | | | | not usable |
| Metric3D v2 | weights licence unstated (code BSD-2) | | | | unclear: ask the authors |
| VGGT-1B-Commercial | gated, commercial except military | not documented | | 1B | poor fit |
| ZoeDepth `Intel/zoedepth-nyu` | MIT | metric | none | 0.3B | outdated |

Residual risk for every candidate: the training sets include data with non-commercial terms
(DA3-Metric: Waymo, ScanNet++, ARKitScenes; MapAnything-Apache: ScanNet++). The same question is
open for OneFormer and ADE20K (README, licence question 1).

## What a swap takes

- Built: `depth.Da3Estimator` beside `MogeEstimator`, the same `RoomGeometry`, chosen with
  `MARBLE_GEOMETRY=da3`; the focal from EXIF, else DA3-Base's intrinsics.
- Not done: the scan's thresholds were tuned on MoGe's output (plane bands,
  `CAMERA_HEIGHT_RANGE_MM`, the faces' noise bands) and are not retuned for DA3.

## Measured: DA3 against MoGe-2 on our rooms (2026-12-11)

`MARBLE_GEOMETRY=da3` (`depth.Da3Estimator`: DA3-Metric's depth, DA3-Base's focal, 504 px input).

**Floor-wall angle** on the 34 benchmark rooms with corrected floor and wall masks: a plane fitted
to the floor's points and to each wall's should meet at 90 deg (a wrong focal or bent depth tilts them).

| Geometry | Median error | 90th pct | Walls within 3 deg |
|---|---|---|---|
| MoGe-2 | 0.73 deg | 2.7 deg | 90 % |
| DA3-Metric + DA3-Base focal | 1.60 deg (1.33 at 1008 px) | 4.5 deg (5.3) | 78 % (76) |
| DA3-Metric + MoGe's focal | 1.86 deg | 6.5 deg | 67 % |

DA3-Base's field of view is about 16 deg narrower than MoGe's on most rooms; 35 of the 36 rooms have
no EXIF, so neither is checked against a true focal. On the one room with EXIF, DA3 with that focal
was square (0.3 deg).

**The benchmark**, tuning split (24 rooms), both with freshly estimated depth
(`scripts/benchmark.py --run --split tuning --fresh-depth`; results `20261211-213944.json` MoGe,
`20261211-214156.json` DA3):

| Kind | IoU MoGe -> DA3 | Missed | Boundary F |
|---|---|---|---|
| floor | 0.918 -> 0.904 | +1.05 % | -0.218 |
| wall | 0.821 -> 0.784 | +4.37 % | -0.147 |
| countertop | 0.614 -> 0.547 | +3.13 % | -0.144 |
| tile on object | 17.13 % -> 15.94 % | | |

The drawn wall outline within 3 px is worse on 23 of 24 rooms; the seam between floor and wall is
further from the truth (median 0 -> 3.6 px) though it leaves fewer bare gaps. Two biases favour MoGe:
the scan's thresholds were tuned on its depth, and the truth keeps edges a person accepted from a
MoGe scan. On the edges a person drew, the two are about even.

**Verdict:** DA3 works as a drop-in (every room scanned) but is measurably worse; it is not the
default. Making it competitive means retuning the depth-gated steps on its output, and a better focal
than DA3-Base's.
