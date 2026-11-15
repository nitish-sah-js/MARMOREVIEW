"""Room scan at upload: every tileable surface of a room photo as an editable quad.

From the semantic labels and MoGe points of one photo: fit the room planes
(`layout.py`), compute each plane's alpha (`coverage.py`), turn each plane into the
usual `geometry.Plane` (quad + mm size) and choose where its tile grid starts, the way
an installer would lay it:
  - walls: rows start at the floor line, columns at the corner with the wall to the
    left (else the corner to the right, else the leftmost visible pixel);
  - floor: rows run parallel to the base line of the largest wall, starting on it at
    that wall's corner;
  - countertop: rows run along the front edge line, starting on it.
The grid origin is stored as `offset_mm`, plane coordinates passed to
`render.sample_plane`. The ceiling only cuts the walls; it is not a surface.

Results are cached per room under `storage/scans/{room_id}/`.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from dataclasses import dataclass, field

import cv2
import numpy as np

from .. import storage
from .coverage import surface_alphas
from .depth import RoomGeometry
from .geometry import MIN_EDGE_QUAD_PX, MIN_QUAD_EDGE_PX, Plane, intrinsics, plane_from_fit, quad_is_valid
from .labels import COUNTERTOP
from .layout import ScanPlane, absorb_floor_specks, drop_furniture_walls, fit_room_planes
from .objects import refine_objects
from . import slab_edge

log = logging.getLogger("marble")

ALPHA_ON = 0.5  # a pixel belongs to a surface's mask from this alpha on
MIN_SURFACE_PX = 100  # surfaces with fewer such pixels are dropped
CORNER_MIN_DEG = 20.0  # two walls form a corner only if their normals differ this much
TOUCH_PX = 3  # walls whose masks come this close are neighbours


@dataclass
class ScanSurface:
    id: str  # "floor", "wall-1".., "counter-1", "counter-1-edge"
    kind: str  # floor | wall | countertop | counter_edge
    label: str  # "Floor", "Wall 1", "Countertop 1", "Countertop 1 edge"
    plane: Plane  # quad + mm size
    offset_mm: tuple[float, float]  # plane coordinates of the tile-grid origin
    alpha: np.ndarray  # float32 (h, w), 0..1
    # Partitions (`partition.py`): lines (x1, y1, x2, y2) across the surface, and the tile of
    # each part (key -> marble id, or None for no tile); parts not listed take the layer's.
    splits: list[list[float]] = field(default_factory=list)
    parts: dict[str, str | None] = field(default_factory=dict)
    # A countertop's front face: the geometry of its band (the top's plane, the
    # face's plane, the gravity and the arm's columns), so the band can be
    # computed again for another slab thickness. None for the other surfaces,
    # and for the scans made before this was kept (they keep their band's alpha).
    edge: dict | None = None


@dataclass
class RoomScan:
    status: str  # "ok" | "unavailable"
    surfaces: list[ScanSurface] = field(default_factory=list)
    labels: np.ndarray | None = None  # uint8 label map the scan was made from


# ---------------------------------------------------------------- plane coordinates


def _plane_coords(plane: Plane, X: np.ndarray, K: np.ndarray) -> np.ndarray:
    """(u, v) mm of the 3D point X (camera frame) lying on the plane of `plane`."""
    q = np.linalg.inv(plane.homography()) @ (K @ X)
    return q[:2] / q[2]


def _transfer(src: Plane, uv, dst: Plane) -> np.ndarray:
    """Coordinates on `dst` of the point (u, v) of `src` that lies on both planes."""
    q = np.linalg.inv(dst.homography()) @ src.homography() @ [uv[0], uv[1], 1.0]
    return q[:2] / q[2]


def _mask_coords(plane: Plane, mask: np.ndarray) -> np.ndarray:
    """(N, 2) plane coordinates of the mask's boundary pixels.

    Plane coordinates are linear-fractional in the pixel position, so their extremes
    over the mask lie on its boundary: min / max of these are exact."""
    contours = cv2.findContours(mask.astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)[0]
    xs, ys = np.vstack([c.reshape(-1, 2) for c in contours]).T
    q =np.column_stack([xs, ys, np.ones_like(xs)]).astype(np.float64) @ np.linalg.inv(plane.homography()).T
    return q[:, :2] / q[:, 2:]


def _meet(*planes: ScanPlane) -> np.ndarray:
    """A point on all `planes` (their intersection line: the one nearest the camera)."""
    A = np.array([p.normal for p in planes], np.float64)
    b = np.array([p.distance for p in planes], np.float64)
    return np.linalg.lstsq(A, b, rcond=None)[0]


def _touch(a: np.ndarray, b: np.ndarray) -> bool:
    grown = cv2.dilate(a.astype(np.uint8), np.ones((2 * TOUCH_PX + 1,) * 2, np.uint8)).astype(bool)
    return bool((grown & b).any())


def _corner(a: ScanPlane, b: ScanPlane) -> bool:
    return abs(float(a.normal @ b.normal)) < np.cos(np.radians(CORNER_MIN_DEG))


# ---------------------------------------------------------------- surfaces


def _wall_offset(i, walls, masks, floor: ScanPlane | None, K) -> tuple[float, float]:
    sp, plane = walls[i]
    uv = _mask_coords(plane, masks[sp.id])
    u = None
    for j in (i - 1, i + 1):  # the corner on the left, else the one on the right
        if 0 <= j < len(walls):
            other = walls[j][0]
            if _corner(sp, other) and _touch(masks[sp.id], masks[other.id]):
                corner = _meet(sp, other, floor) if floor is not None else _meet(sp, other)
                u = float(_plane_coords(plane, corner, K)[0])
                break
    if u is None:
        u = float(uv[:, 0].min())
    v = float(_plane_coords(plane, _meet(sp, floor), K)[1]) if floor is not None else float(uv[:, 1].max())
    return u, v


def _gravity(planes: list[ScanPlane]) -> np.ndarray | None:
    """Down (camera frame) from the fitted planes: the floor's normal, else the
    ceiling's, else the corner line of the two most different walls; None without any.
    (Plain walls give vanishing points little to go on, see the photo of a bare corner.)"""
    by_kind: dict[str, list[ScanPlane]] = {}
    for p in planes:
        by_kind.setdefault(p.kind, []).append(p)
    if "floor" in by_kind:
        return by_kind["floor"][0].normal
    if "ceiling" in by_kind:
        return -by_kind["ceiling"][0].normal  # normals point from the camera to the plane
    walls = by_kind.get("wall", [])
    pairs = [(abs(float(a.normal @ b.normal)), a, b) for i, a in enumerate(walls) for b in walls[i + 1:]]
    pairs = [pair for pair in pairs if pair[0] < np.cos(np.radians(CORNER_MIN_DEG))]
    if not pairs:
        return None
    _, a, b = min(pairs, key=lambda pair: pair[0])
    down = np.cross(a.normal, b.normal)
    down /= np.linalg.norm(down)
    return down if down[1] > 0 else -down  # the camera is roughly upright: down is +y


def _surfaces(image_bgr, planes: list[ScanPlane], alphas: dict[str, np.ndarray], f: float) -> list[ScanSurface]:
    h, w = image_bgr.shape[:2]
    K = intrinsics(f, w, h)
    masks = {p.id: alphas[p.id] >= ALPHA_ON for p in planes}
    shown = [p for p in planes if masks[p.id].sum() >= MIN_SURFACE_PX]
    by_id = {p.id: p for p in shown}
    floor = by_id.get("floor")
    down = _gravity(planes)

    def fit(p: ScanPlane, surface: str, min_edge_px: float = MIN_QUAD_EDGE_PX, **kw) -> Plane | None:
        """The surface's quad, or None if it is not one /api/render accepts (valid, on screen)."""
        plane = plane_from_fit(image_bgr, masks[p.id], surface, f, p.normal, p.distance,
                               min_edge_px=min_edge_px, **kw)
        if plane is None:
            return None
        q = plane.quad
        on_screen = (q >= 0).all() and (q[:, 0] <= w).all() and (q[:, 1] <= h).all()
        if not (on_screen and quad_is_valid(q, min_edge_px)):
            log.info("scan: %s dropped, its quad is not usable", p.id)
            return None
        return plane

    walls = []  # (ScanPlane, Plane), left to right
    for p in shown:
        if p.kind == "wall" and (plane := fit(p, "wall", down=down)) is not None:
            walls.append((p, plane))
    largest = max(walls, key=lambda wp: alphas[wp[0].id].sum(), default=None)

    out: list[ScanSurface] = []

    def add(id_, kind, label, p, plane, offset):
        out.append(ScanSurface(id_, kind, label, plane, (float(offset[0]), float(offset[1])), alphas[p.id]))

    if floor is not None:
        grid = largest[0].normal if largest is not None else None
        plane = fit(floor, "floor", grid_dir=grid)
        if plane is not None:
            offset = (0.0, 0.0)
            if largest is not None:
                i = next(k for k, wp in enumerate(walls) if wp is largest)
                # The largest wall's grid origin lies on its floor line, i.e. on the floor too.
                offset = _transfer(largest[1], _wall_offset(i, walls, masks, floor, K), plane)
            add("floor", "floor", "Floor", floor, plane, offset)

    for k, (p, plane) in enumerate(walls):
        add(f"wall-{k + 1}", "wall", f"Wall {k + 1}", p, plane, _wall_offset(k, walls, masks, floor, K))

    n = 0
    for top in (p for p in shown if p.kind == "countertop"):
        # a worktop can have more than one front face (an L-shaped one has one per arm)
        edges = [p for p in shown if p.id.startswith(f"{top.id}-edge")]
        edge = edges[0] if edges else None
        # the edge is a slab 40 mm thick seen from the side: a few pixels wide
        edge_plane = fit(edge, "wall", down=down, min_edge_px=MIN_EDGE_QUAD_PX) if edge is not None else None
        if edge_plane is None:
            edge, edges = None, []
        grid = edge.normal if edge is not None else (largest[0].normal if largest is not None else None)
        plane = fit(top, "countertop", grid_dir=grid)
        if plane is None:
            continue  # the edge is only shown with its top
        n += 1
        offset = (0.0, 0.0)
        if edge is not None:
            v = _plane_coords(plane, _meet(top, edge), K)[1]
            offset = (float(_mask_coords(plane, masks[top.id])[:, 0].min()), float(v))
        add(f"counter-{n}", "countertop", f"Countertop {n}", top, plane, offset)
        for j, e in enumerate(edges):
            eid = f"counter-{n}-edge" + ("" if j == 0 else str(j + 1))
            ep = fit(e, "wall", down=down, min_edge_px=MIN_EDGE_QUAD_PX)
            if ep is None:
                continue
            # the band's geometry, so the band can be computed again for another
            # slab thickness (the thickness is the product's, not the room's)
            geom = {
                "top_normal": [float(x) for x in top.normal],
                "top_distance": float(top.distance),
                "face_normal": [float(x) for x in e.normal],
                "face_distance": float(e.distance),
                "down": [float(x) for x in (down if down is not None else top.normal)],
                "col_ranges": slab_edge.column_ranges(e.columns) if e.columns is not None else [],
                # the focal the planes were fitted with (the geometry model's own:
                # the room's focal may be the photo's, and the two do not mix)
                "focal_px": float(f),
            }
            out.append(ScanSurface(eid, "counter_edge", f"Countertop {n} edge", ep,
                                   _transfer(plane, offset, ep), alphas[e.id], edge=geom))
    return out


def scan_room(image_bgr: np.ndarray, labels: np.ndarray | None, geo: RoomGeometry | None,
              focal_px: float, refiner=None) -> RoomScan:
    """All tileable surfaces of the photo; "unavailable" without labels or geometry.

    `focal_px` must be the focal length the points were measured with (MoGe's own).
    `refiner` redraws object outlines (`objects.get_refiner`; None = classical)."""
    if labels is None or geo is None:
        return RoomScan("unavailable")
    t0 = time.perf_counter()
    promoted = np.zeros(labels.shape, bool)
    planes = fit_room_planes(labels, geo, promoted, image_bgr)
    if promoted.any():
        # The surfaces the labeller called something else (a worktop it called a
        # "shelf") are surfaces, not objects: they are labelled as such, so the
        # object cut keeps them and the object refinement leaves them alone.
        labels = labels.copy()
        labels[promoted] = COUNTERTOP
    # Cleaned labels are used from here on and stored (manual surfaces cut with them too).
    labels, planes = absorb_floor_specks(image_bgr, labels, planes, geo)
    labels, planes = drop_furniture_walls(labels, planes, geo)  # cabinets labelled wall
    t1 = time.perf_counter()
    labels = refine_objects(image_bgr, labels, refiner, geo, planes, protect=promoted)
    t2 = time.perf_counter()
    alphas = surface_alphas(image_bgr, labels, planes, focal_px, geo)  # gated by the points
    t3 = time.perf_counter()
    surfaces = _surfaces(image_bgr, planes, alphas, focal_px)
    t4 = time.perf_counter()
    log.info("scan: planes %.2fs (%d), objects %.2fs, alphas %.2fs, quads %.2fs (%d surfaces: %s)",
             t1 - t0, len(planes), t2 - t1, t3 - t2, t4 - t3, len(surfaces), ", ".join(s.id for s in surfaces))
    return RoomScan("ok", surfaces, labels)


# ---------------------------------------------------------------- cache


def _dir(room_id: str):
    return storage.root() / "scans" / room_id


_locks: dict[str, threading.RLock] = {}
_locks_guard = threading.Lock()


def room_lock(room_id: str) -> threading.RLock:
    """The lock serialising one room's scan files: hold it around a load-modify-save
    (saves and loads take it too, so a reader never sees half of a save)."""
    with _locks_guard:
        return _locks.setdefault(room_id, threading.RLock())


def _write_atomic(path, data: bytes) -> None:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def save_scan(room_id: str, scan: RoomScan) -> None:
    d = _dir(room_id)
    d.mkdir(parents=True, exist_ok=True)

    def png(name, img):
        _write_atomic(d / name, cv2.imencode(".png", img)[1].tobytes())

    with room_lock(room_id):
        if scan.labels is not None:
            png("labels.png", scan.labels)
        for s in scan.surfaces:
            png(f"{s.id}.png", np.clip(np.rint(s.alpha * 255), 0, 255).astype(np.uint8))
        meta = {
            "status": scan.status,
            # 2: a countertop's front face keeps the geometry of its band, so the
            # band can be computed again for another slab thickness. 1 (or none):
            # the scans made before that, which keep the band they were made with.
            "scan_version": 2,
            "surfaces": [
                {"id": s.id, "kind": s.kind, "label": s.label, "quad": s.plane.quad.tolist(),
                 "width_mm": s.plane.width_mm, "height_mm": s.plane.height_mm, "source": s.plane.source,
                 "focal_px": s.plane.focal_px, "offset_mm": list(s.offset_mm),
                 "splits": [list(map(float, ln)) for ln in s.splits], "parts": dict(s.parts),
                 "edge": s.edge}
                for s in scan.surfaces
            ],
        }
        _write_atomic(d / "scan.json", json.dumps(meta).encode("utf-8"))  # last: marks the scan complete
        keep = {f"{s.id}.png" for s in scan.surfaces} | {"labels.png"}
        for old in d.glob("*.png"):  # alphas of surfaces removed since the last save
            if old.name not in keep:
                old.unlink()


def load_scan(room_id: str) -> RoomScan | None:
    d = _dir(room_id)
    p = d / "scan.json"
    with room_lock(room_id):
        if not p.exists():
            return None
        meta = json.loads(p.read_text(encoding="utf-8"))

        def png(name):
            return cv2.imdecode(np.fromfile(d / name, np.uint8), cv2.IMREAD_GRAYSCALE)

        surfaces = []
        for m in meta["surfaces"]:
            plane = Plane(np.array(m["quad"], np.float64), m["width_mm"], m["height_mm"], m["source"], m["focal_px"])
            alpha = png(f"{m['id']}.png").astype(np.float32) / 255
            surfaces.append(ScanSurface(m["id"], m["kind"], m["label"], plane, tuple(m["offset_mm"]), alpha,
                                        m.get("splits", []), m.get("parts", {}), m.get("edge")))
        labels = png("labels.png") if (d / "labels.png").exists() else None
    return RoomScan(meta["status"], surfaces, labels)


def load_labels(room_id: str) -> np.ndarray | None:
    """Just the scan's label map (None if the room has none), without its alphas."""
    p = _dir(room_id) / "labels.png"
    with room_lock(room_id):
        if not p.exists():
            return None
        return cv2.imdecode(np.fromfile(p, np.uint8), cv2.IMREAD_GRAYSCALE)


def scan_block(scan: RoomScan | None) -> dict:
    """The scan as the API returns it."""
    if scan is None:
        return {"status": "unavailable", "surfaces": []}
    return {
        "status": scan.status,
        "surfaces": [
            {"id": s.id, "kind": s.kind, "label": s.label, "quad": s.plane.quad.round(2).tolist(),
             "width_mm": round(s.plane.width_mm, 1), "height_mm": round(s.plane.height_mm, 1),
             "offset_mm": [round(s.offset_mm[0], 1), round(s.offset_mm[1], 1)],
             "splits": [[round(v, 1) for v in ln] for ln in s.splits], "parts": dict(s.parts)}
            for s in scan.surfaces
        ],
    }
