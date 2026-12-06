"""The skirting: a strip of the floor's tile standing upright along the foot of a wall.

Arrays in, arrays out. A wall is given by its plane in the room's frame (`level.wall_frames`,
after `roomscale.scaled_frames`: the plane's mm are real mm) and its floor line, the frame's
grid origin `v` (`floor_v_mm`): `wall_frames` puts the origin on the line where the wall's
plane meets the floor's, and the wall's `v` axis is gravity (`_surface_frame`, the wall held
upright by `level._upright`), so the floor line is a line of constant `v` and the wall's
height above it is `floor_v_mm - v`, in the plane's own mm.

- `foot` closes a wall's alpha down to its floor line, adding only what is surely wall.
- `band` is the part of a foot within a height above the line: the skirting's alpha.
- `under` closes the floor's alpha up to the feet drawn over it.

**A wall's columns are its uprights**: the lines of constant `u` on its plane (vertical in
the room), not the photo's columns. With the camera pitched or rolled the uprights lean in
the photo (by up to a pixel in five near the edges of an ordinary photo); a fill down the
photo's columns would step off the wall's edge (a door's jamb, the end of a wall the floor
reaches past) on one side and leave a wedge on the other. Each pixel's own upright is walked
up the photo one row at a time (`_up_to_outline`)."""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from .level import UNDERLAP_PX, gap_px

HEIGHT_MM = 100.0  # the skirting's height, real mm
FOOT_REACH_MM = 200  # a wall's outline this close to its floor line is closed down to it (real mm)
# A wall whose frame's floor line is farther than this from where the photo shows the wall
# meeting the floor (the median over its seam's columns) is misjudged by the geometry: it gets
# no foot and no band (the gate's 6995: 98 mm and 61 mm off; the walls that held were within
# 38 mm). Fewer seam columns than SEAM_MIN_COLS say nothing (the wall's foot is hidden).
SEAM_TOL_MM = 50.0
SEAM_MIN_COLS = 20
# A band only under a wall: a column gets one where the wall's outline stands at least this
# far above the band's top (a strip of wall under a door or a window is no wall's foot)
STAND_MM = 40.0
STAND_SHARE = 0.8
STAND_SIDE_PX = 2
# The tolerance the compose gives `room_edges.on_plane` for a wall's own points, times the
# wall's distance (the model's mm, as the points): 75 mm at 5 m, as `level._upright` takes a
# wall's points. Something standing farther than that from the wall is not the wall.
ON_WALL_TOL_FRAC = 0.015
_ROW_PAD = 2


@dataclass
class _Coords:
    """A band of the photo's rows on a plane: `u`, `v` (mm) of each pixel's centre, the
    length of `v`'s gradient (mm per px), and where those mean something (`ok`: the pixel's
    ray meets the plane in front, and `v` grows down the photo)."""
    y0: int
    u: np.ndarray
    v: np.ndarray
    grad: np.ndarray
    ok: np.ndarray
    x0: int = 0


def _inverse(plane) -> np.ndarray:
    return np.linalg.inv(plane.homography())


def _rows(Hi: np.ndarray, v_lo: float, v_hi: float, h: int, w: int) -> tuple[int, int]:
    """The rows the lines v = v_lo and v = v_hi cross (lines of a plane are lines in the
    photo, so their ends bound them), padded; every row when a line runs off to infinity."""
    ys = []
    for c in (v_lo, v_hi):
        for x in (0.0, w - 1.0):
            den = Hi[1, 1] - c * Hi[2, 1]
            if abs(den) < 1e-12:
                return 0, h
            ys.append((c * (Hi[2, 0] * x + Hi[2, 2]) - Hi[1, 0] * x - Hi[1, 2]) / den)
    if not np.isfinite(ys).all():
        return 0, h
    return max(0, int(np.floor(min(ys))) - _ROW_PAD), min(h, int(np.ceil(max(ys))) + _ROW_PAD + 1)


def _coords(plane, Hi: np.ndarray, y0: int, y1: int, w: int, x0: int = 0) -> _Coords:
    """The coordinates of rows y0..y1, columns x0..w."""
    x = np.arange(x0, w, dtype=np.float64)[None, :]
    y = np.arange(y0, y1, dtype=np.float64)[:, None]
    U = Hi[0, 0] * x + Hi[0, 1] * y + Hi[0, 2]
    V = Hi[1, 0] * x + Hi[1, 1] * y + Hi[1, 2]
    W = Hi[2, 0] * x + Hi[2, 1] * y + Hi[2, 2]
    cx, cy = np.asarray(plane.quad, np.float64).mean(0)
    front = np.sign(Hi[2, 0] * cx + Hi[2, 1] * cy + Hi[2, 2]) or 1.0  # the side the quad is on
    ok = W * front > 1e-12
    Wd = np.where(ok, W, 1.0)
    v = V / Wd
    dvdx = (Hi[1, 0] - v * Hi[2, 0]) / Wd
    dvdy = (Hi[1, 1] - v * Hi[2, 1]) / Wd
    grad = np.hypot(dvdx, dvdy)
    ok &= (dvdy > 0) & (grad > 1e-12)  # down the photo is down the wall
    return _Coords(y0, U / Wd, v, np.where(ok, grad, 1.0), ok, x0)


def _up_to_outline(Hi: np.ndarray, c: _Coords, can: np.ndarray, seed: np.ndarray, w: int) -> np.ndarray:
    """The pixels of `can` (band coordinates: `c`'s rows and columns, `w` the photo column
    its window ends at) from which the wall's upright through the
    pixel's own centre, walked up one row at a time, crosses only pixels of `can` before
    it meets one of `seed`. Each row's pixel is the one nearest the exact upright (the
    walk does not step from pixel to pixel, which would drift half a pixel a row and creep
    past a jamb); an upright leaning more than 45 deg in the photo is not followed."""
    ys, xs = np.nonzero(can)
    out = np.zeros_like(can)
    if not len(ys):
        return out
    u = c.u[ys, xs]
    den = Hi[0, 0] - u * Hi[2, 0]
    # An upright is a line of the photo: over the window's rows it drifts sideways by at most
    # its lean times the rows (followed only up to 45 deg). A pixel with no seed above it within
    # that drift cannot meet one: it is not walked (the answer is the same, the walk is shorter)
    lean = np.abs(u * Hi[2, 1] - Hi[0, 1]) / np.maximum(np.abs(den), 1e-12)
    reach = int(np.ceil(can.shape[0] * min(float(lean.max()), 1.0))) + 1
    above = np.zeros_like(seed)
    above[1:] = np.logical_or.accumulate(seed, axis=0)[:-1]
    above = cv2.dilate(above.astype(np.uint8), np.ones((1, 2 * reach + 1), np.uint8)).astype(bool)
    near = above[ys, xs]
    ys, xs, u, den = ys[near], xs[near], u[near], den[near]
    if not len(ys):
        return out
    state = np.zeros(len(ys), np.int8)  # 0 walking, 1 met the outline, -1 stopped
    state[np.abs(den) < 1e-12] = -1
    x_prev = (xs + c.x0).astype(np.float64)
    for k in range(1, can.shape[0]):
        live = np.nonzero(state == 0)[0]
        if not len(live):
            break
        r = ys[live] - k
        gone = r < 0
        state[live[gone]] = -1
        live, r = live[~gone], r[~gone]
        yp = (c.y0 + r).astype(np.float64)
        xp = (u[live] * (Hi[2, 1] * yp + Hi[2, 2]) - Hi[0, 1] * yp - Hi[0, 2]) / den[live]
        # an upright that leaves the photo sideways goes on along its border pixel: the
        # outline beyond it cannot be seen, the nearest pixel of the row stands for it
        xi = np.clip(np.rint(xp), c.x0, w - 1).astype(np.int64) - c.x0
        ok = np.abs(xp - x_prev[live]) <= 1.0
        state[live[~ok]] = -1
        live, r, xp, xi = live[ok], r[ok], xp[ok], xi[ok]
        met = seed[r, xi]
        state[live[met]] = 1
        state[live[~met & ~can[r, xi]]] = -1
        x_prev[live] = xp
    done = state == 1
    out[ys[done], xs[done]] = True
    return out


def foot(alpha: np.ndarray, plane, floor_v_mm: float, blocked: np.ndarray,
         on_wall: np.ndarray) -> np.ndarray:
    """The wall's alpha closed down to its floor line and ended on it.

    Down each of the wall's columns (its uprights, see the module) from the wall's own
    outline where that comes within `FOOT_REACH_MM` of the line (a pixel of `alpha` >= 0.5
    there), through pixels that are `on_wall` (its depth point on the wall's plane:
    `room_edges.on_plane`) and not `blocked`, stopping at the first that is not, and at
    the line: so never across a gap sideways, never past something that stands in front
    of the wall, and nothing in a room without depth points (`on_wall` all False). A foot
    hidden behind a sofa (the outline stops on the sofa's top, beyond reach) is left alone.

    Only adds: a pixel of `alpha` is never lowered, one at or above 0.5 never touched, and
    a pixel added takes its share of the area above the line (at least 0.5: only pixels
    whose centre is above it are added), and under a pixel it added, the one whose centre is
    within half a pixel below the line takes its share too (less than 0.5), so a closed edge
    is soft on both sides of the line (with only the centres above it, the gate's eb42
    showed a staircase). With nothing to add it returns `alpha` itself."""
    h, w = alpha.shape[:2]
    if not on_wall.any():
        return alpha
    Hi = _inverse(plane)
    y0, y1 = _rows(Hi, floor_v_mm - FOOT_REACH_MM, floor_v_mm, h, w)
    if y1 - y0 < 2:
        return alpha
    # only the columns the outline or the wall's points reach, and one beside them on each
    # side that is neither (an upright stepping into it stops there, as it would beyond it)
    cols = np.nonzero((on_wall[y0:y1] | (alpha[y0:y1] >= 0.5)).any(0))[0]
    if not len(cols):
        return alpha
    x0, x1 = max(int(cols[0]) - 1, 0), min(int(cols[-1]) + 2, w)
    c = _coords(plane, Hi, y0, y1, x1, x0)
    a = alpha[y0:y1, x0:x1]
    seed = (a >= 0.5) & c.ok & (c.v >= floor_v_mm - FOOT_REACH_MM)
    free = on_wall[y0:y1, x0:x1] & ~blocked[y0:y1, x0:x1]
    can = (a < 0.5) & free & c.ok & (c.v < floor_v_mm)
    if not seed.any() or not can.any():
        return alpha
    filled = _up_to_outline(Hi, c, can, seed, x1)
    if not filled.any():
        return alpha
    cover = np.clip(0.5 + (floor_v_mm - c.v) / c.grad, 0.0, 1.0)  # the share above the line
    under = np.zeros_like(filled)  # the half pixel below the line, under a pixel just added
    under[1:] = filled[:-1]
    under &= (c.v >= floor_v_mm) & (c.v < floor_v_mm + 0.5 * c.grad) & c.ok & ~blocked[y0:y1, x0:x1] & (a < cover)
    filled |= under
    out = alpha.astype(np.float32, copy=True)
    part = out[y0:y1, x0:x1]
    part[filled] = np.maximum(a[filled], cover[filled])
    return out


def band(foot_alpha: np.ndarray, plane, floor_v_mm: float, height_mm: float,
         below_mm: float = 0.0) -> np.ndarray:
    """The part of `foot_alpha` within `height_mm` above the floor line (the plane's mm), as
    a float32 alpha: both its edges are the lines' own, anti-aliased by each pixel's share
    (signed distance over `v`'s gradient), so its top is straight whatever the outline
    was, and its bottom ends on the line. Never more than `foot_alpha`.

    `below_mm`: the foot is taken this far below the line too, so the band's bottom is the
    wall's own outline where that reaches below the line (on real rooms the planes' line is
    a few mm off the photo's seam, and cut at the line the band left a strip of the wall's
    tile between itself and the floor)."""
    return band_with_zone(foot_alpha, plane, floor_v_mm, height_mm, below_mm)[0]


def band_with_zone(foot_alpha: np.ndarray, plane, floor_v_mm: float, height_mm: float,
                   below_mm: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    """`band`, and its zone: the pixels wholly below the band's top line, down to `below_mm`
    under the floor line (where a laid wall is its band, `over_wall`)."""
    return band_parts(foot_alpha, plane, floor_v_mm, height_mm, below_mm)[:2]


def band_parts(foot_alpha: np.ndarray, plane, floor_v_mm: float, height_mm: float,
               below_mm: float = 0.0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(`band`, its zone (`band_with_zone`), the columns where the wall stands above it
    (`standing`)), from one pass over the rows from `STAND_MM` above the band down to
    `below_mm` under the floor line, in the columns the foot reaches."""
    h, w = foot_alpha.shape[:2]
    out, zone, stand = np.zeros((h, w), np.float32), np.zeros((h, w), bool), np.zeros(w, bool)
    if height_mm <= 0:
        return out, zone, stand
    top_v, low = floor_v_mm - height_mm, floor_v_mm + max(0.0, below_mm)
    Hi = _inverse(plane)
    y0, y1 = _rows(Hi, top_v - STAND_MM, low, h, w)
    if y1 <= y0:
        return out, zone, stand
    cols = np.nonzero((foot_alpha[y0:y1] > 0).any(0))[0]
    if not len(cols):
        return out, zone, stand
    x0, x1 = cols[0], cols[-1] + 1
    c = _coords(plane, Hi, y0, y1, x1, x0)
    f = foot_alpha[y0:y1, x0:x1]
    top = np.clip(0.5 + (c.v - top_v) / c.grad, 0.0, 1.0)
    bottom = np.clip(0.5 + (low - c.v) / c.grad, 0.0, 1.0)
    strip = np.where(c.ok, np.minimum(top, bottom), 0.0)
    out[y0:y1, x0:x1] = np.minimum(f, strip)
    zone[y0:y1, x0:x1] = c.ok & (c.v - top_v >= 0.5 * c.grad) & (c.v < low + 0.5 * c.grad)
    rng = c.ok & (c.v >= top_v - STAND_MM - c.grad) & (c.v < top_v - 0.5 * c.grad)
    n = rng.sum(0)
    wall = (rng & (f >= 0.5)).sum(0)
    st = np.zeros(w, np.uint8)
    st[x0:x1] = (n > 0) & (wall >= STAND_SHARE * n)
    stand = cv2.dilate(st[None, :], np.ones((1, 2 * STAND_SIDE_PX + 1), np.uint8))[0].astype(bool)
    return out, zone, stand


def seam_offset(wall_alpha: np.ndarray, floor_alpha: np.ndarray, plane, floor_v_mm: float) -> float | None:
    """How far below its frame's floor line the photo shows the wall meeting the floor (mm of
    the plane; negative: above it): the median over the columns where the wall's outline ends
    within `level.gap_px` of the floor's, of the `v` of that end (the lowest wall pixel's bottom
    edge). None with fewer than `SEAM_MIN_COLS` such columns."""
    h, w = wall_alpha.shape[:2]
    on = wall_alpha >= 0.5
    has = on.any(0)
    if not has.any():
        return None
    low = h - 1 - np.argmax(on[::-1], axis=0)  # each column's lowest wall pixel
    gap = gap_px((h, w))
    floor = cv2.dilate((floor_alpha >= 0.5).astype(np.uint8), np.ones((2 * gap + 1, 1), np.uint8)).astype(bool)
    xs = np.nonzero(has)[0]
    xs = xs[floor[np.minimum(low[xs] + 1, h - 1), xs]]
    if len(xs) < SEAM_MIN_COLS:
        return None
    ys = low[xs] + 1.0  # the pixel's bottom edge
    q = _inverse(plane) @ np.stack([xs + 0.5, ys, np.ones(len(xs))])
    ok = np.abs(q[2]) > 1e-12
    if ok.sum() < SEAM_MIN_COLS:
        return None
    return float(np.median(q[1, ok] / q[2, ok]) - floor_v_mm)


def standing(foot_alpha: np.ndarray, plane, floor_v_mm: float, height_mm: float) -> np.ndarray:
    """The columns (bool, per photo column) where the wall's outline stands above its band:
    at least `STAND_SHARE` of the column's pixels from the band's top up to `STAND_MM` above
    it are the wall's (a door's ragged lower corner leaves the wall reaching a little above the
    band's top beside it: half of that reach counted as a wall). A standing column reaches
    `STAND_SIDE_PX` to each side, so the band keeps the soft side edge its wall's foot has (at
    a corner the wall's last column is under half its own: without it the joint on the corner
    went)."""
    return band_parts(foot_alpha, plane, floor_v_mm, height_mm)[2]


def over_wall(wall_alpha: np.ndarray, band_alpha: np.ndarray,
              zone: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(the band's alpha, what it covers) for a laid wall's band, drawn right after its wall.
    Below the band's top line (`zone`) the band is the wall: it is laid over what was there
    before the wall (the wall gives none of the zone), its alpha is the wall's outline (never
    more), and it covers what the wall and the band covered together, a + b - ab (nothing more
    of the photo shows than before). Drawn the wall at c and the band over it at c where both
    end on the same soft edge (the wall's foot on the floor line), the pixel kept c(1 - c) of
    the wall's tile: a light line between a dark band and a dark floor (the gate's every room).
    Above the zone (the band's top edge) the band is laid over the wall, covering its alpha."""
    a = np.clip(wall_alpha, 0.0, 1.0).astype(np.float32)
    band_out = np.clip(band_alpha, 0.0, 1.0).astype(np.float32)
    cover = band_out.copy()
    rows = np.nonzero(zone.any(1))[0]
    if not len(rows):
        return band_out, cover
    y = slice(rows[0], rows[-1] + 1)
    a, b, z = a[y], band_out[y].copy(), zone[y]
    band_out[y] = np.where(z, np.maximum(a, b), b)
    cover[y] = np.where(z, a + b - a * b, b)
    return band_out, cover


def _disk(r: int) -> np.ndarray:
    return cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))


def _reach(start: np.ndarray, through: np.ndarray, steps: int, up: bool) -> np.ndarray:
    """The pixels of `through` that `start` reaches in at most `steps` rows straight up (or
    down), through `through` only."""
    out = np.zeros_like(start)
    cur = start
    for _ in range(steps):
        nxt = np.zeros_like(cur)
        if up:
            nxt[:-1] = cur[1:]
        else:
            nxt[1:] = cur[:-1]
        cur = nxt & through
        if not cur.any():
            break
        out |= cur
    return out


def under(floor_alpha: np.ndarray, feet: np.ndarray, blocked: np.ndarray) -> np.ndarray:
    """The floor's alpha closed up to the feet drawn over it (`feet`: the walls' feet and
    bands as one alpha), as `level.join_walls` closes two walls: the strip of photo between
    the floor and a foot goes to the floor, and the floor reaches `level.UNDERLAP_PX` under
    the foot's edge, so no photo shows where their soft edges meet.

    **Up, column by column**, never sideways: a pixel of the strip is reached from the floor
    straight up and from a foot straight down, each within the walls' gap (`level.gap_px`),
    through pixels that are neither and not `blocked` (an object and its margin, another
    surface: the feet must not be in it). Closed with a disk, as two walls are, the floor
    went sideways from a foot beside a box onto the box's lowest rows (a box the label model
    called wall is not blocked, and its lowest 75 mm are as near the floor's plane as the
    depth can tell). Never a pixel of `blocked`. With nothing to close it returns
    `floor_alpha` itself."""
    fl, ft = floor_alpha >= 0.5, feet >= 0.5
    if not fl.any() or not ft.any():
        return floor_alpha
    r = gap_px(floor_alpha.shape)
    free = ~fl & ~ft & ~blocked
    gap = _reach(fl, free, r, up=True) & _reach(ft, free, r, up=False)
    reach = _reach(fl | gap, ft & ~blocked, UNDERLAP_PX, up=True)
    new = gap | reach
    if not new.any():
        return floor_alpha
    zone = cv2.dilate(new.astype(np.uint8), _disk(UNDERLAP_PX + 3)).astype(bool)
    soft = cv2.GaussianBlur((fl | new).astype(np.float32), (0, 0), 0.8)
    out = np.where(zone, np.maximum(floor_alpha, soft), floor_alpha).astype(np.float32)
    return np.where(blocked, floor_alpha, out).astype(np.float32)  # the blur must not reach in
