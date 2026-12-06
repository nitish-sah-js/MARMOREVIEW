"""What the room's depth points say about a pixel's surface: arrays in, arrays out.

Everything here is in the **model's** millimetres: the points (`RoomGeometry.points`) and
the planes fitted to them (`layout.ScanPlane`, `level.wall_planes`) are, and a fit or a
tolerance must be in the same mm as the points it is compared with (`Room.scale` converts
to real mm only where a surface is drawn, never for a fit: CLAUDE.md, "Two kinds of
millimetres")."""
from __future__ import annotations

from collections.abc import Iterable

import numpy as np

from .depth import RoomGeometry


def on_plane(geo: RoomGeometry | None, normal, distance: float, shape, tol_mm: float,
             beside: Iterable[tuple] = ()) -> np.ndarray:
    """Bool mask, the photo's size: the pixels whose depth points lie on the plane
    {X : normal @ X == distance} within `tol_mm` (the model's mm, as the points are).

    A pixel is judged by the cell of the point grid it lies in (`points[i, j]` is pixel
    (j * stride, i * stride); the cell of pixel (x, y) is the up to four points around it,
    the ones `coverage.depth_gate` interpolates between): it is on the plane when at least
    one valid point of its cell lies on it and **none lies off it**. So the mask errs
    towards whatever stands in front of the plane, by up to one cell, as the scan errs
    towards objects; a thing narrower than the grid between points on the plane cannot
    be seen by depth at all, and is on it.

    `beside`: other planes ((normal, distance) pairs, the same mm) whose points are no
    evidence against this one: a wall's cells next to its floor line hold floor points,
    next to a corner the other wall's, and alone those would stop the wall a cell short
    of its foot. A cell of `beside` points only is not on the plane.

    No depth (`geo` None), or no point on the plane: all False. A point grid that is not
    the photo's (`ceil(h / stride)` x `ceil(w / stride)`) is a caller's error: ValueError."""
    planes = [(normal, distance)] + list(beside)
    return _on_planes(geo, planes, shape, tol_mm, first_only=True)


def on_any_plane(geo: RoomGeometry | None, planes: Iterable[tuple], shape, tol_mm: float) -> np.ndarray:
    """The pixels on any of `planes` ((normal, distance) pairs), each judged with the others
    beside it: the union of `on_plane(geo, n_i, d_i, shape, tol_mm, beside=the others)`, in one
    pass (a cell is against every plane alike: a valid point near none of them)."""
    return _on_planes(geo, list(planes), shape, tol_mm, first_only=False)


def _on_planes(geo: RoomGeometry | None, planes: list, shape, tol_mm: float, first_only: bool) -> np.ndarray:
    """`on_plane` of the first of `planes` (the rest beside it), or of any of them."""
    h, w = shape[:2]
    out = np.zeros((h, w), bool)
    if geo is None or not planes:
        return out
    ph, pw = geo.valid.shape
    s = int(geo.stride)
    if (ph, pw) != (-(-h // s), -(-w // s)) or geo.points.shape[:2] != (ph, pw):
        raise ValueError(f"the point grid {(ph, pw)} at stride {s} is not that of a {h} x {w} photo")
    pts = geo.points.astype(np.float64)
    ok = geo.valid & np.isfinite(pts).all(-1)
    pts = np.where(ok[..., None], pts, 0.0)

    def near(n, d) -> np.ndarray:
        return ok & (np.abs(pts @ np.asarray(n, np.float64) - float(d)) <= tol_mm)

    nears = [near(n, d) for n, d in planes]
    on = nears[0] if first_only else np.logical_or.reduce(nears)
    if not on.any():
        return out
    against = ok & ~np.logical_or.reduce(nears)

    def any_corner(grid: np.ndarray) -> np.ndarray:
        g = np.pad(grid, ((0, 1), (0, 1)), mode="edge")  # the last row / column: its own points
        return g[:-1, :-1] | g[1:, :-1] | g[:-1, 1:] | g[1:, 1:]

    cell = any_corner(on) & ~any_corner(against)
    iy = np.minimum(np.arange(h) // s, ph - 1)
    ix = np.minimum(np.arange(w) // s, pw - 1)
    return cell[np.ix_(iy, ix)]
