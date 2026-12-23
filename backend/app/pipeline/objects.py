"""Object outlines at full resolution (room scan).

The labeller works at 640 px on the short side, so its OBJECT outlines are off by
several pixels at the photo's size: a halo of old floor around furniture, or tile on
its edge. Every OBJECT region that borders a tileable surface (floor, wall,
countertop) is redrawn here, in the label map itself, so the scan's alphas and the
surfaces added by hand later cut along the same outline:

- with SAM 2 (`SamRefiner`), prompted with the region's box and a point inside it,
  reusing the click segmenter's image embedding (one `set_image` per room). SAM's
  masks come from 256 x 256 logits: right object, but edges off by a pixel or two,
  rounded corners, and sometimes a chunk missing where two labelled objects touch, so
  its outline is then snapped to the photo by GrabCut (`snap_outline`);
- a region SAM gets wrong as a whole (touching furniture labelled as one region that
  spans the photo: shelves, counter and fridge) is prompted again tile by tile along
  its outline (`SamRefiner.refine_tiled`), each tile with its own box, a point on the
  object and one on the surface;
- otherwise, and wherever SAM disagrees with the label, with GrabCut in a band of
  `band_px` around the label outline (`ClassicRefiner`).

A refined outline may grow at most `band` px beyond the label's (`band_px`), keeps the
label's interior, and must overlap the label (IoU >= MIN_IOU), else the label is kept
and grown by COARSE_GROW_PX (a coarse outline: when unsure the pixel is the object's).
Shrinking is asymmetric, because colour cannot tell a label halo from an object that
looks like the floor (a thin leg in front of a similar floor would be cut away): a
labelled pixel may only be taken off an object within FREE_REMOVE_PX of the label's
outline (the safety margin covers that ring again), or deeper if its MoGe point lies
on one of the room's fitted planes. Pixels taken off an object get the label of the
nearest non-object pixel.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import cv2
import numpy as np

from .depth import RoomGeometry
from .labels import COUNTERTOP, FLOOR, OBJECT, WALL

log = logging.getLogger("marble")

BAND_FRAC = 0.014  # refinement band, fraction of the short side (labels' error grows with the photo)
MIN_BAND_PX = 10
SNAP_FRAC, MIN_SNAP_PX = 0.004, 3  # GrabCut band around a SAM outline
MIN_IOU = 0.5  # a refined outline must overlap the label this much
MIN_INSIDE = 0.9  # ...or lie this much within the label (a thin object under a fat label has a low IoU)
MIN_KEPT = 0.3  # ...and keep this much of the label: a third is a thin object under a label three times
# its width; a corner of it is some other thing
MIN_REFINE_PX = 64  # smaller regions keep the (grown) label
MAX_REFINED = 32  # the largest regions are refined, the rest keep the (grown) label
COARSE_GROW_PX = 2  # a label that could not be refined is grown this far
FREE_REMOVE_PX = 1.5  # labelled pixels this close to the outline may be dropped on colour alone
PLANE_TOL_FRAC = 0.015  # deeper ones only where the 4 grid points around are this close to a plane
# (fraction of its distance; layout's narrowest band, so a chair foot is rarely taken for floor)
# ...or, up to one grid stride on from such pixels (the points' resolution), if no kept
# object pixel nearby is within this 8-bit Lab distance of it (a colour edge):
EDGE_CONTRAST = 15.0
GRABCUT_ITERS = 3
MAX_UPSCALED_PX = 1_000_000  # GrabCut crops up to this size (after 2x upscaling) are cut at 2x
SURFACE_CODES = (FLOOR, WALL, COUNTERTOP)  # regions next to these are refined
SAM_BATCH = 8  # SAM prompts per forward pass (bounds GPU memory of the full-size masks)
TILE_BANDS = 8  # a region SAM cannot take whole is prompted in tiles of this many bands


@dataclass
class Region:
    """One OBJECT component, cropped to `roi` = (x0, y0, x1, y1)."""
    roi: tuple[int, int, int, int]
    label: np.ndarray  # bool, roi-sized: the labelled pixels


def band_px(shape: tuple[int, ...]) -> int:
    return max(MIN_BAND_PX, int(round(BAND_FRAC * min(shape[:2]))))


def snap_px(shape: tuple[int, ...]) -> int:
    return max(MIN_SNAP_PX, int(round(SNAP_FRAC * min(shape[:2]))))


def _disk(r: int) -> np.ndarray:
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def _grabcut(image_bgr: np.ndarray, roi, sure: np.ndarray, maybe: np.ndarray, prior: np.ndarray,
             upscale: bool) -> np.ndarray | None:
    """GrabCut in `roi`: `sure` object, `maybe` undecided (`prior` = probably object),
    the rest background; bool roi-sized mask, None if GrabCut cannot run. Crops up to
    MAX_UPSCALED_PX are cut at twice the resolution with `upscale` (nearest neighbour):
    that halves GrabCut's pull towards short outlines, so thin legs keep their width
    across a wide undecided band."""
    x0, y0, x1, y1 = roi
    crop = image_bgr[y0:y1, x0:x1]
    gc = np.full(sure.shape, cv2.GC_BGD, np.uint8)
    gc[maybe] = cv2.GC_PR_BGD
    gc[maybe & prior] = cv2.GC_PR_FGD
    gc[sure] = cv2.GC_FGD
    scale = 2 if upscale and 4 * gc.size <= MAX_UPSCALED_PX else 1
    if scale > 1:
        crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
        gc = cv2.resize(gc, None, fx=scale, fy=scale, interpolation=cv2.INTER_NEAREST)
    try:
        cv2.setRNGSeed(0)  # GrabCut seeds its colour models with k-means: same photo, same cut
        bgd, fgd = np.zeros((1, 65), np.float64), np.zeros((1, 65), np.float64)
        cv2.grabCut(np.ascontiguousarray(crop), gc, None, bgd, fgd, GRABCUT_ITERS, cv2.GC_INIT_WITH_MASK)
    except cv2.error:  # e.g. no background pixel in the crop
        return None
    fg = ((gc == cv2.GC_FGD) | (gc == cv2.GC_PR_FGD)).astype(np.float32)
    if scale > 1:  # a pixel is the object's if at least half of it is (ties: object)
        fg = cv2.resize(fg, (x1 - x0, y1 - y0), interpolation=cv2.INTER_AREA)
    return fg >= 0.5


def _erode(m: np.ndarray, r: int) -> np.ndarray:
    return cv2.erode(m.astype(np.uint8), _disk(r), borderType=cv2.BORDER_REPLICATE).astype(bool)


def _dilate(m: np.ndarray, r: int) -> np.ndarray:
    return cv2.dilate(m.astype(np.uint8), _disk(r)).astype(bool)


class ClassicRefiner:
    """GrabCut on the region's box: the label's interior is object, beyond `band` of it
    background, the band in between is decided by the colours (at 2x, see `_grabcut`)."""
    name = "classic"

    def refine(self, image_bgr: np.ndarray, regions: list[Region], band: int) -> list[np.ndarray | None]:
        return [_grabcut(image_bgr, r.roi, _erode(r.label, band), _dilate(r.label, band), r.label, True)
                for r in regions]


def snap_outline(image_bgr: np.ndarray, region: Region, mask: np.ndarray, snap: int, band: int) -> np.ndarray | None:
    """`mask` (a model's outline of the region) snapped to the photo: GrabCut decides
    every pixel within `snap` of its outline and every pixel where it and the label
    disagree; the model's interior and the label's (beyond `band`) are object. So a part of a labelled region the
    model left out (two touching objects, a speckle hole) is kept if it looks like the
    object, and a labelled halo is dropped if it looks like the surface around it."""
    label = region.label
    sure = _erode(mask, snap) | _erode(label, band)
    maybe = _dilate(mask, snap) | label
    return _grabcut(image_bgr, region.roi, sure, maybe, mask, False)


class SamRefiner:
    """SAM 2 prompted with each region's box (grown by `band`) and its innermost pixel;
    of SAM's candidate masks the one that overlaps the label most."""
    name = "sam2"

    def __init__(self, segmenter, room_id: str):
        self.segmenter, self.room_id = segmenter, room_id

    def refine(self, image_bgr: np.ndarray, regions: list[Region], band: int) -> list[np.ndarray | None]:
        h, w = image_bgr.shape[:2]
        boxes, points = [], []
        for r in regions:
            x0, y0 = r.roi[:2]
            ys, xs = np.nonzero(r.label)
            boxes.append([max(xs.min() + x0 - band, 0), max(ys.min() + y0 - band, 0),
                          min(xs.max() + x0 + band, w - 1), min(ys.max() + y0 + band, h - 1)])
            dist = cv2.distanceTransform(np.pad(r.label, 1).astype(np.uint8), cv2.DIST_L2, 3)[1:-1, 1:-1]
            py, px = np.unravel_index(int(dist.argmax()), dist.shape)
            points.append([px + x0, py + y0])
        out: list[np.ndarray | None] = []
        for i in range(0, len(regions), SAM_BATCH):
            chunk = regions[i:i + SAM_BATCH]
            masks = self.segmenter.predict_boxes(self.room_id, image_bgr, np.array(boxes[i:i + SAM_BATCH], np.float32),
                                                 np.array(points[i:i + SAM_BATCH], np.float32))
            if masks is None:  # SAM failed (e.g. out of memory): the classical path takes over
                out.extend([None] * len(chunk))
                continue
            for r, cand in zip(chunk, masks):
                x0, y0, x1, y1 = r.roi
                crops = cand[:, y0:y1, x0:x1]
                out.append(crops[int(np.argmax([_iou(c, r.label) for c in crops]))])
        return out


    def refine_tiled(self, image_bgr: np.ndarray, region: Region, band: int) -> np.ndarray | None:
        """The region's outline from SAM prompted per tile (TILE_BANDS x `band` px) that
        the outline crosses: a box around the tile's labelled part (grown by `band`, kept
        within the tile grown by `band`), a point on its deepest labelled pixel and one
        on its deepest unlabelled pixel. Of each tile's candidates the one overlapping the
        label there most is kept, if by IoU >= MIN_IOU; elsewhere the label stays. None
        if SAM fails."""
        x0, y0, x1, y1 = region.roi
        label = region.label
        h, w = label.shape
        tile = TILE_BANDS * band
        cells, boxes, points, kinds = [], [], [], []
        for ty in range(0, h, tile):
            for tx in range(0, w, tile):
                cl = label[ty:ty + tile, tx:tx + tile]
                if cl.all() or not cl.any():
                    continue
                ch, cw = cl.shape
                ys, xs = np.nonzero(cl)
                gx0, gy0 = max(tx - band, 0), max(ty - band, 0)
                gx1, gy1 = min(tx + cw + band, w) - 1, min(ty + ch + band, h) - 1
                boxes.append([x0 + max(tx + xs.min() - band, gx0), y0 + max(ty + ys.min() - band, gy0),
                              x0 + min(tx + xs.max() + band, gx1), y0 + min(ty + ys.max() + band, gy1)])
                pos = cv2.distanceTransform(np.pad(cl, 1).astype(np.uint8), cv2.DIST_L2, 3)[1:-1, 1:-1]
                neg = cv2.distanceTransform(np.pad(~cl, 1).astype(np.uint8), cv2.DIST_L2, 3)[1:-1, 1:-1]
                (py, px), (ny, nx) = (np.unravel_index(int(d.argmax()), d.shape) for d in (pos, neg))
                points.append([[x0 + tx + px, y0 + ty + py], [x0 + tx + nx, y0 + ty + ny]])
                cells.append((ty, tx, ch, cw))
        out = label.copy()
        if not cells:
            return out
        labels = np.tile(np.array([[1, 0]], np.int32), (len(cells), 1))
        for i in range(0, len(cells), SAM_BATCH):
            masks = self.segmenter.predict_boxes(
                self.room_id, image_bgr, np.array(boxes[i:i + SAM_BATCH], np.float32),
                np.array(points[i:i + SAM_BATCH], np.float32), labels[i:i + SAM_BATCH])
            if masks is None:
                return None
            for (ty, tx, ch, cw), cand in zip(cells[i:i + SAM_BATCH], masks):
                cl = label[ty:ty + ch, tx:tx + cw]
                crops = cand[:, y0 + ty:y0 + ty + ch, x0 + tx:x0 + tx + cw]
                ious = [_iou(c, cl) for c in crops]
                if max(ious) >= MIN_IOU:
                    out[ty:ty + ch, tx:tx + cw] = crops[int(np.argmax(ious))]
        return out


def get_refiner(room_id: str):
    """SAM 2 refinement if the click segmenter is SAM 2, else the classical one."""
    from .segment import get_segmenter

    seg = get_segmenter()
    return SamRefiner(seg, room_id) if hasattr(seg, "predict_boxes") else ClassicRefiner()


def _iou(a: np.ndarray, b: np.ndarray) -> float:
    union = np.count_nonzero(a | b)
    return np.count_nonzero(a & b) / union if union else 0.0


def _agrees(refined: np.ndarray | None, label: np.ndarray) -> bool:
    """A refined outline agrees with the label when it overlaps it (IoU >= MIN_IOU), or when
    it lies inside it (MIN_INSIDE) and keeps MIN_KEPT of it: the thin object the label was
    drawn fat around. False for None or an empty mask."""
    if refined is None:
        return False
    n = np.count_nonzero(refined)
    if n == 0:
        return False
    if _iou(refined, label) >= MIN_IOU:
        return True
    both = np.count_nonzero(refined & label)
    return both >= MIN_INSIDE * n and both >= MIN_KEPT * np.count_nonzero(label)


def _regions(labels: np.ndarray, band: int) -> tuple[list[Region], np.ndarray]:
    """The OBJECT components to refine (largest first), and a mask of the others."""
    h, w = labels.shape
    obj = (labels == OBJECT).astype(np.uint8)
    count, comp, stats, _ = cv2.connectedComponentsWithStats(obj, connectivity=8)
    surface = np.isin(labels, SURFACE_CODES)
    pad = 2 * band
    regions, rest = [], np.zeros((h, w), bool)
    k = _disk(band)
    for c in sorted(range(1, count), key=lambda c: -stats[c, cv2.CC_STAT_AREA]):
        x, y, bw, bh, area = stats[c]
        x0, y0, x1, y1 = max(x - pad, 0), max(y - pad, 0), min(x + bw + pad, w), min(y + bh + pad, h)
        m = comp[y0:y1, x0:x1] == c
        near_surface = (cv2.dilate(m.astype(np.uint8), k).astype(bool) & surface[y0:y1, x0:x1]).any()
        if not near_surface:
            continue  # only next to OTHER / ceiling: nothing is tiled there
        if area < MIN_REFINE_PX or len(regions) >= MAX_REFINED:
            rest[y0:y1, x0:x1] |= m
        else:
            regions.append(Region((x0, y0, x1, y1), m))
    return regions, rest


def _accept(region: Region, refined: np.ndarray | None, band: int) -> np.ndarray | None:
    """The refined outline limited to `band` px from the label's, with the label's
    interior kept; None if it does not overlap the label enough."""
    if not _agrees(refined, region.label):
        return None
    lab = region.label.astype(np.uint8)
    k = _disk(band)
    inner = cv2.erode(lab, k, borderType=cv2.BORDER_REPLICATE).astype(bool)
    return (refined & cv2.dilate(lab, k).astype(bool)) | inner


def _on_planes(geo: RoomGeometry | None, planes, shape) -> np.ndarray:
    """Pixels whose four surrounding MoGe grid points all lie on one of `planes` (so a
    pixel next to an object, whose nearest grid point may be on the surface, is not
    taken as proof)."""
    if geo is None or not planes:
        return np.zeros(shape, bool)
    on_grid = np.zeros(geo.valid.shape, bool)
    with np.errstate(invalid="ignore"):
        for p in planes:
            res = np.abs(geo.points.astype(np.float64) @ p.normal - p.distance)
            on_grid |= geo.valid & (res < PLANE_TOL_FRAC * p.distance)
    h, w = shape
    ph, pw = on_grid.shape
    y0 = np.minimum(np.arange(h) // geo.stride, ph - 1)
    x0 = np.minimum(np.arange(w) // geo.stride, pw - 1)
    y1, x1 = np.minimum(y0 + 1, ph - 1), np.minimum(x0 + 1, pw - 1)
    return (on_grid[np.ix_(y0, x0)] & on_grid[np.ix_(y0, x1)] & on_grid[np.ix_(y1, x0)]
            & on_grid[np.ix_(y1, x1)])


def _edge_steps(crop: np.ndarray, label: np.ndarray, cut: np.ndarray, wide: np.ndarray,
                droppable: np.ndarray, proven: np.ndarray, others: np.ndarray, steps: int) -> np.ndarray:
    """`droppable` plus the pixels of `cut` & `wide` up to `steps` px on from the `proven` ones
    (surface by their points) that no kept object pixel within `steps` + 1 px looks
    like (8-bit Lab distance > EDGE_CONTRAST). The points are a grid (every
    `stride`-th pixel), so their evidence stops up to a stride short of the true edge;
    a halo there differs from all of the object next to it, while an object that looks
    like the floor has pixels like it nearby, so it keeps them."""
    if not proven.any() or not (cut & ~droppable).any():
        return droppable
    lab = cv2.cvtColor(crop, cv2.COLOR_BGR2LAB).astype(np.float32)
    kept = (label & ~cut) | others
    h, w = label.shape
    r = steps + 1
    dy, dx = np.mgrid[-r:r + 1, -r:r + 1]
    dy, dx = dy.ravel(), dx.ravel()
    k3 = np.ones((3, 3), np.uint8)
    grown = proven
    for _ in range(steps):
        surface = droppable | (~label & ~others)  # a touching object is no surface
        reach = cv2.dilate(grown.astype(np.uint8), k3).astype(bool)
        grown = grown | (reach & surface)  # the chain may cross unlabelled / dropped pixels
        ys, xs = np.nonzero(cut & wide & ~droppable & reach)
        if not len(ys):
            continue
        ny, nx = np.clip(ys[:, None] + dy, 0, h - 1), np.clip(xs[:, None] + dx, 0, w - 1)
        d = np.linalg.norm(lab[ny, nx] - lab[ys, xs][:, None], axis=-1)
        nearest = np.where(kept[ny, nx], d, np.inf).min(1)  # most similar kept object pixel
        ok = np.isfinite(nearest) & (nearest > EDGE_CONTRAST)
        step = np.zeros_like(cut)
        step[ys[ok], xs[ok]] = True
        droppable, grown = droppable | step, grown | step
    return droppable


def refine_objects(image_bgr: np.ndarray, labels: np.ndarray, refiner=None,
                   geo: RoomGeometry | None = None, planes=None,
                   protect: np.ndarray | None = None,
                   trace: list[dict] | None = None) -> np.ndarray:
    """Labels with every OBJECT region next to a tileable surface redrawn at full
    resolution (a copy). `refiner`: `SamRefiner` / `ClassicRefiner` (default); the
    classical one also redoes whatever SAM gets wrong. `geo` + `planes` (the room's
    fitted `ScanPlane`s): evidence for dropping labelled pixels deeper than
    FREE_REMOVE_PX; without them only that outer ring can be dropped.
    `protect`: pixels the refinement must not touch - a countertop's top that the
    labeller called "cabinet" and the geometry promoted must not be swallowed by
    the cabinet's outline again.
    `trace`: a list gets one dict per refined region, in region order (`roi`, `label_px`,
    `via`, `proposed_px`, `cut_px`, `dropped_px`, `released_px`, `blocked_px`, `added_px`):
    what the refinement did to that object. It changes nothing in the result."""
    t0 = time.perf_counter()
    classic = ClassicRefiner()
    refiner = refiner or classic
    band = band_px(labels.shape)
    if protect is not None and protect.any():
        # the protected pixels are not part of any object region
        labels = labels.copy()
        labels[protect] = COUNTERTOP
    regions, rest = _regions(labels, band)
    if not regions and not rest.any():
        return labels

    try:
        first = refiner.refine(image_bgr, regions, band) if regions else []
    except Exception:  # an optional model failing must not fail the scan
        log.exception("object refinement via %s failed", refiner.name)
        first = [None] * len(regions)
    tiled = 0
    if hasattr(refiner, "refine_tiled"):  # SAM wrong on a whole region: try it in tiles
        for i, (r, m) in enumerate(zip(regions, first)):
            if not _agrees(m, r.label):
                try:
                    first[i] = refiner.refine_tiled(image_bgr, r, band)
                    tiled += first[i] is not None
                except Exception:
                    log.exception("tiled object refinement via %s failed", refiner.name)
    if not isinstance(refiner, ClassicRefiner):  # snap the model's outlines to the photo
        snap = snap_px(labels.shape)
        for i, (r, m) in enumerate(zip(regions, first)):
            if _agrees(m, r.label):
                snapped = snap_outline(image_bgr, r, m, snap, band)
                first[i] = m if snapped is None else snapped
    accepted = [_accept(r, m, band) for r, m in zip(regions, first)]
    via = [refiner.name if a is not None else None for a in accepted]
    redo = [i for i, a in enumerate(accepted) if a is None]
    if redo and not isinstance(refiner, ClassicRefiner):
        for i, m in zip(redo, classic.refine(image_bgr, [regions[i] for i in redo], band)):
            accepted[i] = _accept(regions[i], m, band)
            via[i] = classic.name if accepted[i] is not None else None

    h, w = labels.shape
    obj = labels == OBJECT
    on_planes = _on_planes(geo, planes, (h, w))
    narrow_r = max(2, -(-geo.stride // 2)) if geo is not None else 2  # parts < ~a stride wide
    added, removed = np.zeros((h, w), bool), np.zeros((h, w), bool)
    for r, a, v in zip(regions, accepted, via):
        x0, y0, x1, y1 = r.roi
        if a is None:
            rest[y0:y1, x0:x1] |= r.label
            if trace is not None:
                trace.append(dict(roi=(x0, y0, x1, y1), label_px=int(r.label.sum()), via=None,
                                  proposed_px=0, cut_px=0, dropped_px=0, released_px=0,
                                  blocked_px=0, added_px=0))
            continue
        added[y0:y1, x0:x1] |= a & ~r.label
        depth = cv2.distanceTransform(r.label.astype(np.uint8), cv2.DIST_L2, cv2.DIST_MASK_PRECISE)
        cut = r.label & ~a
        # Parts narrower than the point grid (a thin leg between grid points) have no point
        # of their own, so their surroundings would "prove" them surface, and a part of
        # <= 2 px lies wholly in the free ring: there only the outermost pixel may go, and
        # never the part's centre ridge, so the safety margin covers the whole part again.
        wide = cv2.morphologyEx(r.label.astype(np.uint8), cv2.MORPH_OPEN, _disk(narrow_r)).astype(bool)
        ridge = depth >= cv2.dilate(depth, np.ones((3, 3), np.uint8))
        free = np.where(wide, depth <= FREE_REMOVE_PX, (depth <= 1.0) & ~ridge)
        proven = cut & wide & on_planes[y0:y1, x0:x1]
        droppable = proven | (cut & free)
        others = obj[y0:y1, x0:x1] & ~r.label  # other objects touching this one
        seeds = on_planes[y0:y1, x0:x1] & (proven | ~obj[y0:y1, x0:x1])
        droppable |= _edge_steps(image_bgr[y0:y1, x0:x1], r.label, cut, wide, droppable, seeds,
                                 others, geo.stride if geo is not None else 0)
        removed[y0:y1, x0:x1] |= droppable
        if trace is not None:
            n_cut, n_dropped = int(cut.sum()), int(droppable.sum())
            trace.append(dict(roi=(x0, y0, x1, y1), label_px=int(r.label.sum()), via=v,
                              proposed_px=int(a.sum()), cut_px=n_cut, dropped_px=n_dropped,
                              released_px=0, blocked_px=n_cut - n_dropped,
                              added_px=int((a & ~r.label).sum())))
    if rest.any():
        added |= cv2.dilate(rest.astype(np.uint8), _disk(COARSE_GROW_PX)).astype(bool) & ~obj
    removed &= ~added
    out = labels.copy()
    if removed.any():
        # Each pixel taken off an object gets the label of the nearest non-object pixel.
        best = np.full((h, w), np.inf, np.float32)
        for code in np.unique(labels[~obj]):
            d = cv2.distanceTransform((labels != code).astype(np.uint8), cv2.DIST_L2, 3)
            closer = removed & (d < best)
            out[closer] = code
            best[closer] = d[closer]
    out[added] = OBJECT
    if protect is not None and protect.any():
        out[protect] = COUNTERTOP  # a promoted countertop's top is not furniture
    n = {name: via.count(name) for name in (refiner.name, classic.name)}
    log.debug("objects: %d regions (%s, kept as labelled %d; %d in tiles), band %d px, %+d object px, %.2fs",
              len(regions), ", ".join(f"{k} {v}" for k, v in n.items()), via.count(None), tiled, band,
              int((out == OBJECT).sum() - obj.sum()), time.perf_counter() - t0)
    return out
