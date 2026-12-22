"""One datum for the walls of a room, and no crack between them.

The automatic scan starts every wall's tile grid on the floor line and on the wall's
corner with its neighbour (`scan._wall_offset`), so the joints of two walls run at the
same heights. A wall the customer fixed by hand used to start its grid on the corner of
its own quad (`offset_mm` (0, 0)): its joints sat a little higher or lower than the
next wall's, at every course - and its quad was the editor's own estimate of the
wall's size and of what is upright, a few percent from the next wall's. `wall_frames`
gives every wall the room's one frame: scale and gravity from the room's depth points,
the floor line as the datum.

Two walls drawn separately also leave a strip of the photo between them at their
corner (each outline keeps clear of the other): `join_walls` closes it.

Both are computed when the room is drawn, from the scan as it is - nothing is stored,
so nothing goes stale when a wall is fixed again.
"""
from __future__ import annotations

import cv2
import numpy as np

from . import config
from .depth import RoomGeometry
from .faces import _edge_kind
from .geometry import fit_plane, intrinsics, plane_from_fit, quad_is_valid, sample_points
from .layout import ScanPlane
from .scan import CORNER_MIN_DEG, _mask_coords, _meet, _plane_coords

MIN_WALL_POINTS = 50
MIN_WALL_INLIERS = 0.5  # of the wall's points on its fitted plane: else its plane is not known
GAP_FRAC, MIN_GAP_PX = 0.008, 4  # walls this far apart (of the photo's short side) are neighbours
UNDERLAP_PX = 2  # the wall drawn first reaches this far under the next one's edge
UPRIGHT_DEG = 20.0  # a wall whose fitted plane leans less than this is held upright
CORNER_REACH_FRAC = 0.045  # how far from two walls' seam the corner of their planes may be


def gap_px(shape) -> int:
    return max(MIN_GAP_PX, round(GAP_FRAC * min(shape[:2])))


def _disk(r: int) -> np.ndarray:
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def _upright(normal: np.ndarray, distance: float, pts: np.ndarray, down: np.ndarray) -> tuple[np.ndarray, float]:
    """The wall's plane held upright (its normal level), through the points that lie on
    the fitted one. A wall's free fit leans a degree or two (2.2 deg on a wall whose
    selection took in a pilaster): a height measured down the photo then leaves the plane,
    and on a wall seen at a grazing angle that lean became 7 % of the height - 45 mm at
    the corner, where its joints must meet the next wall's."""
    lean = abs(float(normal @ down))
    if lean > np.sin(np.radians(UPRIGHT_DEG)):
        return normal, distance  # not a wall that stands: as fitted
    tol = 0.015 * float(np.median(np.linalg.norm(pts, axis=1)))
    on = pts[np.abs(pts @ normal - distance) < tol]
    if len(on) < MIN_WALL_POINTS:
        return normal, distance
    flat = on - np.outer(on @ down, down)  # seen from above: the wall is a line
    centre = flat.mean(0)
    n = np.linalg.svd(flat - centre, full_matrices=False)[2][-2:]  # the two least-spread directions
    n = n[int(np.argmin(np.abs(n @ down)))]  # ... the one that is not gravity itself
    n = n - float(n @ down) * down
    n = n / max(float(np.linalg.norm(n)), 1e-9)
    d = float(n @ centre)
    return (-n, -d) if d < 0 else (n, d)


def wall_planes(surfaces, geo: RoomGeometry, down: np.ndarray | None = None) -> dict[str, ScanPlane]:
    """The plane of every plain wall (not a clad object's face), fitted to the room's
    points under it and, with gravity (`down`), held upright; a wall whose points do
    not lie on one plane is left out."""
    out = {}
    for s in surfaces:
        if s.kind != "wall" or getattr(s, "group", None):
            continue
        mask = s.alpha >= 0.5
        pts = sample_points(geo.points, geo.valid, geo.stride, mask) if mask.any() else np.empty((0, 3))
        fit = fit_plane(pts) if len(pts) >= MIN_WALL_POINTS else None
        if fit is None or fit[2] < MIN_WALL_INLIERS:
            continue
        normal, distance = np.asarray(fit[0], np.float64), float(fit[1])
        if down is not None:
            normal, distance = _upright(normal, distance, pts.astype(np.float64), np.asarray(down, np.float64))
        out[s.id] = ScanPlane(s.id, "wall", normal, distance, mask)
    return out


def wall_frames(surfaces, geo: RoomGeometry, floor: ScanPlane | None, image_bgr: np.ndarray,
                fits: dict[str, ScanPlane] | None = None) -> dict:
    """{wall id: (its plane, its tile grid's origin)} for the plain walls of a room, all in
    the room's one frame; a wall that is left out keeps what it was saved with.

    **The plane** (the quad and its size in mm): fitted to the room's points under the
    wall, held upright by the room's gravity (the floor's normal), for every wall
    alike. A wall made by hand was saved with the quad the editor showed - its own
    estimate of the size and of what is upright (measured on real rooms: 15 % and 6 % off
    the room's scale on two walls of one room); a wall the scan made, with a plane
    fitted free (leaning 0.9 deg on a real one: 12 mm at the corner). Either way its
    joints ran at other heights than the next wall's.

    **The origin**: on the floor line (the one floor plane given), and on the wall's
    corner with a neighbouring wall (the one on its left, else on its right; without
    one, its own left edge).

    Without a floor there is no datum: {}. `fits`: the walls' planes if already fitted
    (`wall_planes` with the floor's normal as gravity)."""
    if floor is None:
        return {}
    h, w = image_bgr.shape[:2]
    K = intrinsics(geo.focal_px, w, h)
    down = np.asarray(floor.normal, np.float64)
    if fits is None:
        fits = wall_planes(surfaces, geo, down)
    near = _disk(gap_px((h, w)) + 2)
    grown = {k: cv2.dilate(p.support.astype(np.uint8), near).astype(bool) for k, p in fits.items()}
    out = {}
    for s in surfaces:
        sp = fits.get(s.id)
        if sp is None:
            continue
        plane = plane_from_fit(image_bgr, sp.support, "wall", geo.focal_px, sp.normal, sp.distance, down=down)
        if plane is None:
            continue
        q = plane.quad
        if not ((q >= 0).all() and (q[:, 0] <= w).all() and (q[:, 1] <= h).all() and quad_is_valid(q)):
            continue
        uv = _mask_coords(plane, sp.support)
        # the floor line under the wall: the point of it nearest the wall's own middle
        line = np.cross(sp.normal, floor.normal)
        if float(np.linalg.norm(line)) < 1e-6:
            continue  # the "wall" is level
        line = line / np.linalg.norm(line)
        on_line = _meet(sp, floor)
        pts = sample_points(geo.points, geo.valid, geo.stride, sp.support)
        foot = on_line + float((pts.mean(0) - on_line) @ line) * line
        if foot[2] <= 1.0:
            continue
        v = float(_plane_coords(plane, foot, K)[1])
        corners = []
        for other_id, other in fits.items():
            if other_id == s.id or abs(float(sp.normal @ other.normal)) >= np.cos(np.radians(CORNER_MIN_DEG)):
                continue
            if not (grown[s.id] & other.support).any():
                continue
            X = _meet(sp, other, floor)
            if X[2] > 1.0:
                corners.append(float(_plane_coords(plane, X, K)[0]))
        middle = float(np.median(uv[:, 0]))
        left = [u for u in corners if u <= middle]
        u = max(left) if left else (min(corners) if corners else float(uv[:, 0].min()))
        out[s.id] = (plane, (u, v))
    return out


def join_walls(alphas: dict[str, np.ndarray], hand: set[str],
               blocked: np.ndarray | None = None) -> dict[str, np.ndarray]:
    """The walls' alphas (in the order they are drawn) with the strip of photo between
    two neighbours closed: each pixel of it goes to the nearer wall, and the wall drawn
    first also reaches a little under the other's edge, so no photo shows through where
    their soft edges meet.

    Only where one of the two was made by hand (`hand`: their ids): the scan's own walls
    already share their seam, and the strips it leaves between them are its margin
    around an object, not a crack. `blocked` (bool): pixels that are not a wall's to take
    (an object and its margin, another surface). Walls that are not neighbours, and
    walls that already meet, come back unchanged."""
    ids = list(alphas)
    if len(ids) < 2 or not hand:
        return dict(alphas)
    shape = alphas[ids[0]].shape
    r = gap_px(shape)
    disk = _disk(r)
    on = {k: alphas[k] >= 0.5 for k in ids}
    taken = np.zeros(shape, bool) if blocked is None else blocked.copy()
    for k in ids:
        taken |= on[k]
    out = {k: alphas[k] for k in ids}
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            if a not in hand and b not in hand:
                continue
            grown_a = cv2.dilate(on[a].astype(np.uint8), disk).astype(bool)
            grown_b = cv2.dilate(on[b].astype(np.uint8), disk).astype(bool)
            if not (grown_a & grown_b).any():
                continue
            closed = cv2.morphologyEx((on[a] | on[b]).astype(np.uint8), cv2.MORPH_CLOSE, _disk(2 * r)).astype(bool)
            wide = _disk(2 * r)  # the strip is as wide as the two walls are apart: within that of both
            gap = (closed & ~taken & cv2.dilate(on[a].astype(np.uint8), wide).astype(bool)
                   & cv2.dilate(on[b].astype(np.uint8), wide).astype(bool))
            if not gap.any():
                continue
            da = cv2.distanceTransform((~on[a]).astype(np.uint8), cv2.DIST_L2, 3)
            db = cv2.distanceTransform((~on[b]).astype(np.uint8), cv2.DIST_L2, 3)
            to_b = gap & (db < da)
            # a is drawn first: it takes the whole strip and a little of b's edge, b is laid over it
            new_a = on[a] | gap | (on[b] & cv2.dilate(gap.astype(np.uint8), _disk(UNDERLAP_PX + 1)).astype(bool))
            new_b = on[b] | to_b
            zone = cv2.dilate(gap.astype(np.uint8), _disk(UNDERLAP_PX + 3)).astype(bool)
            for k, new in ((a, new_a), (b, new_b)):
                soft = cv2.GaussianBlur(new.astype(np.float32), (0, 0), 0.8)
                out[k] = np.where(zone, np.maximum(out[k], soft), out[k]).astype(np.float32)
                on[k] = on[k] | (new & zone)
            taken |= gap
    return out


# sub-pixel samples of a seam pixel (a 4 x 4 grid)
_SUB = [((i + 0.5) / 4 - 0.5, (j + 0.5) / 4 - 0.5) for i in range(4) for j in range(4)]


def _across(pa: ScanPlane, pb: ScanPlane, near: np.ndarray, K: np.ndarray, reach: int) -> np.ndarray:
    """The reach of a corner's seam as a kernel: `reach` px to either side **across** the line
    where the two planes meet, as the picture shows that line near the point `near` (3 px
    thick: the line is rarely along the pixel grid). A disk where the line cannot be drawn
    (behind the camera, or seen end-on)."""
    along = np.cross(pa.normal, pb.normal)
    length = float(np.linalg.norm(along))
    if length < 1e-9:
        return _disk(reach)
    along = along / length
    A = np.stack([pa.normal, pb.normal])
    on_line = near - np.linalg.pinv(A) @ (A @ near - np.array([pa.distance, pb.distance]))
    ends = np.stack([on_line - 500.0 * along, on_line + 500.0 * along])
    if (ends[:, 2] <= 1.0).any():
        return _disk(reach)
    px = (K @ ends.T).T
    px = px[:, :2] / px[:, 2:]
    v = px[1] - px[0]
    n = float(np.hypot(*v))
    if n < 1e-6:
        return _disk(reach)
    ax, ay = -v[1] / n, v[0] / n  # across the line
    k = np.zeros((2 * reach + 1, 2 * reach + 1), np.uint8)
    cv2.line(k, (int(round(reach - ax * reach)), int(round(reach - ay * reach))),
             (int(round(reach + ax * reach)), int(round(reach + ay * reach))), 1, 3)
    return k


def corner_seams(alphas: dict[str, np.ndarray], planes: dict[str, ScanPlane], geo: RoomGeometry,
                 shape) -> dict[str, np.ndarray]:
    """The walls' alphas (in the order they are drawn) with the seam between two walls
    that form a corner drawn on the corner itself: the line where their planes meet.

    A wall's outline ends where it was drawn or scanned to end. At a rounded plaster
    corner that is one side of the cove: on a real room the outlines met 26 px from the
    planes' line, on both corners. The joints of two walls coincide on that line and
    nowhere else, so every joint showed as a step at the seam, however well the walls
    were levelled. Between the outlines' seam and the line a pixel goes to the wall its
    ray meets first (an inside corner; the last, at an outside one) - only among the
    pixels the two walls already have, so nothing new is tiled.

    The wall drawn first keeps the whole strip and the next is laid over it with the
    line as its edge: one clean edge, and no photo between two soft ones. Pairs that
    are not a corner, or whose line is farther than `CORNER_REACH_FRAC` of the photo
    from their seam, are left as they are. That distance is measured **across** the line
    (`_across`; `MARBLE_CLEAN_SEAMS`), so a wall takes a pixel only where it stands beside
    it: measured all round, a wall with a doorway at the corner took 40 px of its
    neighbour's jamb, under its own lintel."""
    ids = [k for k in alphas if k in planes]
    out = dict(alphas)
    if len(ids) < 2:
        return out
    h, w = shape[:2]
    K = intrinsics(geo.focal_px, w, h)
    f, cx, cy = K[0, 0], K[0, 2], K[1, 2]
    reach = max(MIN_GAP_PX, round(CORNER_REACH_FRAC * min(h, w)))
    kr = _disk(reach)
    on = {k: out[k] >= 0.5 for k in ids}
    pts = {k: sample_points(geo.points, geo.valid, geo.stride, on[k]).astype(np.float64) for k in ids}
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            pa, pb = planes[a], planes[b]
            if not len(pts[a]) or not len(pts[b]):
                continue
            kind = _edge_kind((pa.normal, pa.distance), (pb.normal, pb.distance), pts[a], pts[b])
            if kind is None or abs(float(pa.normal @ pb.normal)) >= np.cos(np.radians(CORNER_MIN_DEG)):
                continue
            across = (_across(pa, pb, np.concatenate([pts[a], pts[b]]).mean(axis=0), K, reach)
                      if config.clean_seams_enabled() else kr)  # MARBLE_CLEAN_SEAMS
            zone = ((cv2.dilate(on[a].astype(np.uint8), across).astype(bool) & on[b])
                    | (cv2.dilate(on[b].astype(np.uint8), across).astype(bool) & on[a]))
            if not zone.any():
                continue

            def a_wins(px, py):
                rx, ry = (px - cx) / f, (py - cy) / f
                ca = pa.normal[0] * rx + pa.normal[1] * ry + pa.normal[2]
                cb = pb.normal[0] * rx + pb.normal[1] * ry + pb.normal[2]
                ok_a, ok_b = ca > 1e-9, cb > 1e-9
                ta = pa.distance / np.where(ok_a, ca, 1.0)
                tb = pb.distance / np.where(ok_b, cb, 1.0)
                return ok_a & (~ok_b | ((ta > tb) if kind == "convex" else (ta < tb)))

            ys, xs = np.nonzero(zone)
            y0, y1 = max(0, ys.min() - reach), min(h, ys.max() + reach + 1)
            x0, x1 = max(0, xs.min() - reach), min(w, xs.max() + reach + 1)
            gy, gx = np.mgrid[y0:y1, x0:x1].astype(np.float64)
            win = a_wins(gx, gy).astype(np.uint8)
            zone[y0:y1, x0:x1] &= cv2.dilate(win, kr) != cv2.erode(win, kr)  # near the planes' line
            ys, xs = np.nonzero(zone)
            if not len(ys):
                continue
            part = np.zeros(len(ys), np.float32)
            for ox, oy in _SUB:
                part += a_wins(xs + ox, ys + oy)
            part /= len(_SUB)
            both = np.clip(out[a][ys, xs] + out[b][ys, xs], 0.0, 1.0)
            new_a, new_b = out[a].copy(), out[b].copy()
            new_a[ys, xs] = both  # drawn first: the whole strip, under the next wall's edge
            new_b[ys, xs] = both * (1.0 - part)
            out[a], out[b] = new_a, new_b
            on[a] = on[a] | zone
            on[b] = new_b >= 0.5
    return out
