"""Procedural test scenes: a room with a checker-tiled floor seen in perspective."""
from __future__ import annotations

import cv2
import numpy as np

from app.pipeline import geometry
from app.pipeline.depth import RoomGeometry
from app.pipeline.labels import CEILING, COUNTERTOP, FLOOR, OBJECT, WALL

W, H = 960, 720
F = geometry.default_focal(W, H)
HORIZON_Y = 250.0
VP_X = 600.0


def floor_homography() -> np.ndarray:
    return geometry.horizontal_plane_homography(F, W, H, HORIZON_Y, VP_X, 1400.0)


def make_room(seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """Returns (bgr image, floor mask). Floor ends at a back wall 6 m away."""
    rng = np.random.default_rng(seed)
    Hm = floor_homography()
    img = np.zeros((H, W, 3), np.uint8)
    img[:] = (190, 205, 215)  # wall

    # Checker floor: 600 mm tiles, rendered by inverse mapping.
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float64)
    inv = np.linalg.inv(Hm)
    w = inv[2, 0] * xs + inv[2, 1] * ys + inv[2, 2]
    side = np.sign(inv[2] @ (Hm @ [0, -3000, 1]))
    u = (inv[0, 0] * xs + inv[0, 1] * ys + inv[0, 2]) / w
    v = (inv[1, 0] * xs + inv[1, 1] * ys + inv[1, 2]) / w
    floor = (w * side > 0) & (v > -6000)
    checker = ((np.floor(u / 600) + np.floor(v / 600)) % 2).astype(np.float32)
    shade = np.clip(1.0 - 0.25 * (xs / W), 0.6, 1.0)
    col = (60 + 50 * checker)[..., None] * np.array([1.0, 1.2, 1.5]) * shade[..., None]
    img[floor] = np.clip(col[floor], 0, 255).astype(np.uint8)

    # A "sofa" occluding part of the floor.
    cv2.rectangle(img, (120, 430), (380, 600), (70, 60, 140), -1)
    floor[430:601, 120:381] = False
    noise = rng.normal(0, 3, img.shape)
    img = np.clip(img + noise, 0, 255).astype(np.uint8)
    return img, floor


def make_marble(seed: int = 1, size: int = 512) -> np.ndarray:
    rng = np.random.default_rng(seed)
    base = rng.normal(0, 1, (size // 8, size // 8)).astype(np.float32)
    veins = cv2.resize(base, (size, size), interpolation=cv2.INTER_CUBIC)
    veins = np.abs(np.sin(veins * 3 + np.linspace(0, 12, size)[None, :]))
    img = np.empty((size, size, 3), np.uint8)
    for c, (lo, hi) in enumerate([(150, 235), (150, 238), (155, 242)]):
        img[..., c] = (lo + (hi - lo) * veins).astype(np.uint8)
    return img


def _box_hit(d: np.ndarray, lo, hi) -> tuple[np.ndarray, np.ndarray]:
    """Entry distance of rays from the origin into the box lo..hi (room frame), and the
    axis (0 x, 1 y, 2 z) of the face they enter through. inf where they miss."""
    with np.errstate(divide="ignore", invalid="ignore"):
        t1 = np.asarray(lo, np.float64) / d
        t2 = np.asarray(hi, np.float64) / d
    near = np.where(np.isnan(t1), -np.inf, np.minimum(t1, t2))
    far = np.where(np.isnan(t1), np.inf, np.maximum(t1, t2))
    t_in, t_out = near.max(-1), far.min(-1)
    t = np.where((t_in <= t_out) & (t_in > 0), t_in, np.inf)
    return t, near.argmax(-1)


class Scene:
    """Ray-cast room: tiled floor (y = cam_h) and a tiled back wall, in a room
    frame rotated by `yaw` around the vertical axis. Camera at the origin.

    Optional extras (room frame, mm, y down, so the floor is at y = cam_h):
    `side_wall_x` a left wall at x = side_wall_x, `ceiling_y` a ceiling at y = ceiling_y,
    `counter` (x0, x1, z0, z1, top_y) a countertop: a slab SLAB_MM thick at top_y (its
    top and its edge, both labelled COUNTERTOP) over a cabinet (labelled OBJECT, as
    the labeller calls it),
    `obj` the same kind of box labelled OBJECT (furniture), `obj2` a second one (a
    ledge beside the first: a stepped object), and
    `rug` (x0, x1, z0, z1) a flat rectangle on the floor labelled OBJECT,
    `shadow` (x0, x1, z0, z1, factor) a cast shadow on the floor: its light times
    `factor`, with an 80 mm penumbra (`light` holds the true factor per pixel),
    `bay` (x0, x1, depth, top_y, wall_from) a recess in the back wall between x0 and x1,
    `depth` deep, from the floor up to `top_y`: a window at its back (labelled OBJECT, as
    the labeller calls a window), its reveals and soffit (WALL), and its floor, of which
    the part more than `wall_from` into the bay is labelled WALL - the label model's error
    on the bright floor of a window bay (`bay_floor` holds the bay's floor),
    `skirting_mm` a skirting that high along the foot of the back wall (and of the side
    wall, if there is one), `SKIRTING_DEPTH_MM` proud of it, green, labelled
    `skirting_label` (WALL by default; FLOOR or OBJECT for the label model's other
    readings of it; `skirting` holds its pixels).
    Each pixel shows the nearest hit, so `image`, `labels` and `points` agree."""

    SKIRTING_DEPTH_MM = 15.0  # how far a skirting stands proud of its wall
    SKIRTING = 11  # the part a skirting's pixels show

    SLAB_MM = 40.0  # the thickness of a countertop's slab
    OVER_MM = 30.0  # how far the slab reaches over the cabinet
    # what part of the room a pixel shows
    PARTS = range(1, 9)
    BACK, FLOOR_, SIDE, CEIL, C_TOP, C_SLAB, C_FRONT, OBJ = PARTS
    WINDOW, REVEAL = 9, 10  # a bay's window, and its reveals and soffit

    def __init__(self, f=F, cam_h=1400.0, pitch_deg=25.0, roll_deg=0.0, yaw_deg=15.0,
                 wall_z=5000.0, tile=600.0, wall_tile=400.0, size=(W, H), seed=0,
                 side_wall_x=None, ceiling_y=None, counter=None, counter2=None, obj=None,
                 rug=None, shadow=None, obj2=None, bay=None, skirting_mm=None, skirting_label=WALL):
        self.w, self.h = size
        self.f, self.cam_h, self.tile = f, cam_h, tile
        self.K = geometry.intrinsics(f, self.w, self.h)
        yaw = np.radians(yaw_deg)
        r_yaw = np.array([[np.cos(yaw), 0, np.sin(yaw)], [0, 1, 0], [-np.sin(yaw), 0, np.cos(yaw)]])
        # room -> camera
        self.R = geometry.level_rotation(np.radians(pitch_deg), np.radians(roll_deg)) @ r_yaw
        self.down = self.R @ [0, 1, 0]
        self.wall_normal = self.R @ [0, 0, 1]

        ys, xs = np.mgrid[0:self.h, 0:self.w].astype(np.float64)
        rays = np.stack([xs, ys, np.ones_like(xs)], -1) @ np.linalg.inv(self.K).T
        d = rays @ self.R  # ray directions in the room frame (R^T d)

        # Nearest hit among all primitives; ties keep the earlier one.
        t = np.full(d.shape[:2], np.inf)
        part = np.zeros(d.shape[:2], np.uint8)
        BACK, FLOOR_, SIDE, CEIL, C_TOP, C_SLAB, C_FRONT, OBJ = self.__class__.PARTS

        def add(t_new, code):
            closer = t_new < t
            t[closer] = t_new[closer]
            part[closer] = code[closer] if isinstance(code, np.ndarray) else code

        with np.errstate(divide="ignore", invalid="ignore"):
            t_back = np.where(d[..., 2] > 1e-9, wall_z / d[..., 2], np.inf)
            if bay is not None:  # the back wall has an opening where the bay is
                bx0, bx1, depth, top_y, _ = bay
                hole = (d[..., 0] * t_back > bx0) & (d[..., 0] * t_back < bx1) & (d[..., 1] * t_back > top_y)
                t_back = np.where(hole, np.inf, t_back)
            add(t_back, BACK)
            add(np.where(d[..., 1] > 1e-9, cam_h / d[..., 1], np.inf), FLOOR_)
            if side_wall_x is not None:
                add(np.where(d[..., 0] * side_wall_x > 1e-9, side_wall_x / d[..., 0], np.inf), SIDE)
            if ceiling_y is not None:
                add(np.where(d[..., 1] * ceiling_y > 1e-9, ceiling_y / d[..., 1], np.inf), CEIL)
            if bay is not None:
                z_far = wall_z + depth
                t_win = np.where(d[..., 2] > 1e-9, z_far / d[..., 2], np.inf)
                x_w, y_w = d[..., 0] * t_win, d[..., 1] * t_win
                add(np.where((x_w > bx0) & (x_w < bx1) & (y_w > top_y) & (y_w < cam_h), t_win, np.inf),
                    self.WINDOW)
                for x_r in (bx0, bx1):  # the reveals
                    t_r = np.where(d[..., 0] * x_r > 1e-9, x_r / d[..., 0], np.inf)
                    z_r, y_r = d[..., 2] * t_r, d[..., 1] * t_r
                    add(np.where((z_r > wall_z) & (z_r < z_far) & (y_r > top_y) & (y_r < cam_h), t_r, np.inf),
                        self.REVEAL)
                t_s = np.where(d[..., 1] * top_y > 1e-9, top_y / d[..., 1], np.inf)  # the soffit
                x_s, z_s = d[..., 0] * t_s, d[..., 2] * t_s
                add(np.where((x_s > bx0) & (x_s < bx1) & (z_s > wall_z) & (z_s < z_far), t_s, np.inf),
                    self.REVEAL)
        if skirting_mm is not None:
            far, proud = 1e7, self.SKIRTING_DEPTH_MM
            boards = [((-far, cam_h - skirting_mm, wall_z - proud), (far, cam_h, wall_z))]
            if side_wall_x is not None:  # the side wall's board, on the room's side of it
                x_in = side_wall_x + (proud if side_wall_x < 0 else -proud)
                boards.append(((min(side_wall_x, x_in), cam_h - skirting_mm, -far),
                               (max(side_wall_x, x_in), cam_h, wall_z)))
            for lo, hi in boards:
                add(_box_hit(d, lo, hi)[0], self.SKIRTING)
        if counter is not None:
            x0, x1, z0, z1, top = counter
            # a countertop: a slab (its top and its edge) over a cabinet. The slab
            # reaches over the cabinet, as a countertop does.
            slab_bottom = top + self.SLAB_MM
            tb, axis = _box_hit(d, (x0, top, z0), (x1, slab_bottom, z1))
            add(tb, np.where(axis == 1, C_TOP, C_SLAB).astype(np.uint8))
            tb, axis = _box_hit(d, (x0 + self.OVER_MM, slab_bottom, z0 + self.OVER_MM),
                                 (x1 - self.OVER_MM, cam_h, z1))
            add(tb, np.where(axis == 1, C_FRONT, C_FRONT).astype(np.uint8))
        if counter2 is not None:
            # a second arm: an L-shaped worktop (the two arms meet at a corner)
            x0, x1, z0, z1, top = counter2
            slab_bottom = top + self.SLAB_MM
            tb, axis = _box_hit(d, (x0, top, z0), (x1, slab_bottom, z1))
            add(tb, np.where(axis == 1, C_TOP, C_SLAB).astype(np.uint8))
            tb, axis = _box_hit(d, (x0 + self.OVER_MM, slab_bottom, z0 + self.OVER_MM),
                                (x1 - self.OVER_MM, cam_h, z1))
            add(tb, np.where(axis == 1, C_FRONT, C_FRONT).astype(np.uint8))
        obj_axis = np.full(d.shape[:2], -1, np.int8)
        if obj is not None:
            x0, x1, z0, z1, top = obj
            tb, axis = _box_hit(d, (x0, top, z0), (x1, cam_h, z1))
            add(tb, OBJ)
            obj_axis = np.where(part == OBJ, axis, -1).astype(np.int8)
        obj_box = np.where(part == OBJ, 0, -1).astype(np.int8)
        if obj2 is not None:
            x0, x1, z0, z1, top = obj2
            tb, axis = _box_hit(d, (x0, top, z0), (x1, cam_h, z1))
            second = tb < t
            add(tb, OBJ)
            obj_axis = np.where(second, axis, obj_axis).astype(np.int8)
            obj_box = np.where(second, 1, obj_box).astype(np.int8)

        finite = np.isfinite(t)
        hit = d * np.where(finite, t, 0)[..., None]
        self.points = rays * np.where(finite, t, np.nan)[..., None]  # camera frame, mm
        X, Y, Z = hit[..., 0], hit[..., 1], hit[..., 2]
        on_rug = np.zeros_like(finite)
        if rug is not None:
            on_rug = (part == FLOOR_) & (X >= rug[0]) & (X <= rug[1]) & (Z >= rug[2]) & (Z <= rug[3])

        fl = ((np.floor(X / tile) + np.floor(Z / tile)) % 2).astype(np.float32)
        floor_col = (70 + 60 * fl)[..., None] * np.array([1.0, 1.15, 1.4])
        jx = np.abs(((X / wall_tile) + 0.5) % 1 - 0.5) * wall_tile < 6
        jy = np.abs(((Y / wall_tile) + 0.5) % 1 - 0.5) * wall_tile < 6
        jz = np.abs(((Z / wall_tile) + 0.5) % 1 - 0.5) * wall_tile < 6
        wall_col = np.where((jx | jy)[..., None], [120.0, 125, 130], [200.0, 212, 222])
        side_col = np.where((jz | jy)[..., None], [110.0, 118, 125], [180.0, 196, 210])
        img = np.where((part == FLOOR_)[..., None], floor_col, wall_col)
        img[part == SIDE] = side_col[part == SIDE]
        img[part == CEIL] = (240, 240, 238)
        img[part == C_TOP] = (60, 62, 70)  # dark granite
        img[part == C_SLAB] = (80, 84, 96)  # the slab's edge
        img[part == C_FRONT] = (90, 120, 150)  # the cabinet's front (wood)
        img[part == OBJ] = (70, 60, 140)
        img[part == self.WINDOW] = (215, 228, 236)
        img[part == self.REVEAL] = (190, 200, 210)
        img[part == self.SKIRTING] = (40, 170, 40)  # green
        img[on_rug] = (50, 50, 170)
        img[~finite] = (230, 230, 230)
        self.light = np.ones(d.shape[:2])
        if shadow is not None:
            x0, x1, z0, z1, k = shadow
            with np.errstate(invalid="ignore"):
                inside = np.clip(np.minimum.reduce([X - x0, x1 - X, Z - z0, z1 - Z]) / 80.0 + 0.5, 0, 1)
            self.light = np.where(part == FLOOR_, 1 - (1 - k) * np.nan_to_num(inside), 1.0)
            img = img * self.light[..., None]

        labels = np.zeros(d.shape[:2], np.uint8)
        labels[(part == BACK) | (part == SIDE)] = WALL
        labels[part == FLOOR_] = FLOOR
        labels[part == CEIL] = CEILING
        labels[(part == C_TOP) | (part == C_SLAB)] = COUNTERTOP
        # the cabinet below the slab is furniture, as the labeller calls it
        labels[part == C_FRONT] = OBJECT
        labels[(part == OBJ) | on_rug] = OBJECT
        labels[part == self.WINDOW] = OBJECT  # a window, as the labeller calls it
        labels[part == self.REVEAL] = WALL
        with np.errstate(invalid="ignore"):
            self.bay_floor = (part == FLOOR_) & (Z > wall_z) if bay is not None else np.zeros_like(finite)
            if bay is not None:  # the label model calls the far part of the bay's floor "wall"
                labels[self.bay_floor & (Z > wall_z + bay[4])] = WALL
        self.skirting = part == self.SKIRTING
        labels[self.skirting] = skirting_label
        self.labels = labels  # uint8 codes of app.pipeline.labels
        self.floor = labels == FLOOR
        self.part = part  # which part of the room a pixel shows
        # the face of the `obj` box a pixel shows: the axis (0 x, 1 y, 2 z, room frame)
        # it is perpendicular to; -1 where the box is not seen
        self.obj_axis = np.where(part == OBJ, obj_axis, -1).astype(np.int8)
        # ... and which box it is of: 0 `obj`, 1 `obj2`; -1 neither
        self.obj_box = np.where(part == OBJ, obj_box, -1).astype(np.int8)
        self.wall = (part == BACK) & finite
        rng = np.random.default_rng(seed)
        self.image = np.clip(img + rng.normal(0, 3, img.shape), 0, 255).astype(np.uint8)

    def geometry(self, stride: int = 4, noise: float = 0.0, seed: int = 0, smooth: float = 0.0) -> RoomGeometry:
        """The scene's true points as MoGe would store them, with optional relative depth
        noise: `noise` iid per point (std), `smooth` a low-frequency depth field of ±smooth
        (bends surfaces like a monocular model's errors)."""
        pts = self.points[::stride, ::stride]
        rng = np.random.default_rng(seed)
        if noise:
            pts = pts * (1 + rng.normal(0, noise, pts.shape[:2] + (1,)))
        if smooth:
            field = cv2.resize(rng.normal(0, 1, (2, 2)), pts.shape[1::-1], interpolation=cv2.INTER_CUBIC)
            pts = pts * (1 + smooth * field / np.abs(field).max())[..., None]
        valid = np.isfinite(pts).all(-1)
        return RoomGeometry(pts.astype(np.float32), valid, stride, float(self.f))

    def floor_homography(self) -> np.ndarray:
        """Room floor (x, z) in mm -> pixels."""
        return self.K @ self.R @ np.column_stack([[1, 0, 0], [0, 0, 1], [0, self.cam_h, 0]])

    def to_floor(self, quad) -> np.ndarray:
        q = np.column_stack([quad, np.ones(len(quad))]) @ np.linalg.inv(self.floor_homography()).T
        return q[:, :2] / q[:, 2:]
