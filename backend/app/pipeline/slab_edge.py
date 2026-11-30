"""The slab's edge: the seam between a worktop's top and its front face, and the
band (the face) below it.

The seam is where the top's plane and the face's meet: a straight line in the
picture, the place where the slab's top corner is. The band is the slab's
thickness below it - the face, a few rows tall.

Two things make this fiddly, and both are handled here:

- the fitted face is tilted by a few degrees, so the seam **slopes in 3D** and
  its height changes along the arm (49 mm over one arm of the brick kitchen).
  The band is therefore measured from the seam *line*, per pixel, not from one
  height for the whole arm (which left the band's top edge wandering up to
  17 px below the seam - the wobbly line along a worktop);
- the band's height is the slab's thickness, which is a property of the
  product, not of the room: the scan stores the geometry and the render
  computes the band for the thickness in hand.
"""
from __future__ import annotations

import numpy as np

# The front edge of a worktop: a straight run is a front face (an L-shaped
# worktop has one per arm).
RUN_TOL_PX = 8.0  # the boundary's noise: a run's points are within this of its line
MIN_RUN_PTS = 30  # a shorter piece is not a front face
MAX_RUNS = 4  # a worktop with a corner has one front face per arm
MIN_FIT_PTS = 100  # the points a plane is fitted to (the scan's own minimum)


def seam_rows(top_normal: np.ndarray, top_distance: float, edge_normal: np.ndarray,
              edge_distance: float, f: float, cx: float, cy: float, w: int) -> np.ndarray:
    """The row where the top's plane and the edge's plane meet, per column.

    The ray through a pixel crosses both planes at the same distance there, so
    the seam is the line (d_top · n_edge - d_edge · n_top) · ray = 0.
    """
    a = top_distance * edge_normal - edge_distance * top_normal
    if abs(a[1]) < 1e-6:
        return np.full(w, np.nan)
    xs = np.arange(w, dtype=np.float64)
    return cy - (a[0] * (xs - cx) + a[2] * f) / a[1]


def _band_geometry(top_normal: np.ndarray, top_distance: float, edge_normal: np.ndarray,
                   edge_distance: float, cols: np.ndarray, shape, f: float, cx: float, cy: float,
                   down: np.ndarray, window=None):
    """The slab face's geometry in the picture.

    Returns the signed distance (mm) below the seam for every pixel, the local
    millimetres per image pixel, the pixels where the face is visible, and the
    seam's row per column. The distance is measured along gravity inside the
    face's plane, from the seam line (where the top's plane and the face's
    meet) down. It cannot be one height for the whole arm: the fitted face is
    tilted, so the seam slopes.

    The local scale is analytic. A finite difference of the masked distance
    would be distorted at the first and last column of an arm, where the mask
    ends and the missing values were previously replaced by zero.

    `window` (y0, y1, x0, x1) limits the per-pixel arrays to that part of the
    picture (the seam's rows stay full width).
    """
    h, w = shape
    y0, y1, x0, x1 = window if window is not None else (0, h, 0, w)
    rows = seam_rows(top_normal, top_distance, edge_normal, edge_distance, f, cx, cy, w)
    if not np.isfinite(rows).any():
        return None
    # the gravity direction within the edge's plane (down along the face)
    v = down - float(down @ edge_normal) * edge_normal
    nv = float(np.linalg.norm(v))
    if nv < 1e-6:
        return None
    v /= nv
    slope = float(top_normal @ v)
    if abs(slope) < 1e-6:
        return None

    # The ray through a pixel is r = ((x-cx)/f, (y-cy)/f, 1). Its intersection
    # with the face's plane is X = r * edge_distance / (edge_normal . r).
    # Therefore the signed distance below the seam is
    #
    #   (edge_distance * (top_normal . r)
    #    - top_distance * (edge_normal . r)) / (slope * (edge_normal . r)).
    #
    # This is a ratio of affine functions, so its image-plane derivative is
    # analytic too: the millimetres one pixel covers, at every pixel.
    x = (np.arange(x0, x1, dtype=np.float64)[None, :] - cx) / f
    y = (np.arange(y0, y1, dtype=np.float64)[:, None] - cy) / f
    a = float(top_normal[0]) * x + float(top_normal[1]) * y + float(top_normal[2])
    b = float(edge_normal[0]) * x + float(edge_normal[1]) * y + float(edge_normal[2])
    ok = b > 1e-6
    safe_b = np.where(ok, b, 1.0)
    numerator = edge_distance * a - top_distance * b
    dist = np.where(ok, numerator / (slope * safe_b), -1e9)

    dn_dx = (edge_distance * float(top_normal[0]) - top_distance * float(edge_normal[0])) / f
    dn_dy = (edge_distance * float(top_normal[1]) - top_distance * float(edge_normal[1])) / f
    db_dx = float(edge_normal[0]) / f
    db_dy = float(edge_normal[1]) / f
    denominator = slope * safe_b * safe_b
    dist_dx = np.where(ok, (dn_dx * b - numerator * db_dx) / denominator, 0.0)
    dist_dy = np.where(ok, (dn_dy * b - numerator * db_dy) / denominator, 0.0)
    scale = np.hypot(dist_dx, dist_dy)

    in_cols = np.zeros(w, bool)
    in_cols[cols] = True
    valid = ok & in_cols[None, x0:x1] & np.isfinite(rows)[None, x0:x1]
    return dist, scale, valid, rows


def band_mask(top_normal: np.ndarray, top_distance: float, edge_normal: np.ndarray,
              edge_distance: float, cols: np.ndarray, shape, f: float, cx: float, cy: float,
              down: np.ndarray, thickness_mm: float) -> np.ndarray:
    """The pixels within `thickness_mm` below the seam: the slab's face.

    This is the exact (pixel-centre) mask. Its boundaries are inclusive so it
    is exactly the footprint of `band_alpha` at alpha 0.5.
    """
    geometry = _band_geometry(top_normal, top_distance, edge_normal, edge_distance,
                               cols, shape, f, cx, cy, down)
    if geometry is None:
        return np.zeros(shape, bool)
    dist, _, valid, rows = geometry
    h, _ = shape
    yy = np.arange(h, dtype=np.float64)[:, None]
    return ((dist >= 0) & (dist <= thickness_mm) & valid
            & (yy >= rows[None, :]))


def band_alpha(top_normal: np.ndarray, top_distance: float, edge_normal: np.ndarray,
               edge_distance: float, cols: np.ndarray, shape, f: float, cx: float, cy: float,
               down: np.ndarray, thickness_mm: float) -> np.ndarray:
    """The slab face as fractional coverage, with its top and bottom anti-aliased.

    A straight geometric seam still looks jagged when it is rasterised from
    pixel centres. The signed distance to the seam gives the exact position of
    that boundary; the analytic local scale gives the millimetres one image
    pixel covers, so the transition is one pixel wide at any perspective. The
    screen-space seam guard is kept as well: a flipped or degenerate top plane
    must never draw a face above the seam.

    The returned alpha is 0..1 and has exactly the same footprint as
    `band_mask` at alpha 0.5.
    """
    geometry = _band_geometry(top_normal, top_distance, edge_normal, edge_distance,
                               cols, shape, f, cx, cy, down)
    if geometry is None:
        return np.zeros(shape, np.float32)
    dist, scale, valid, rows = geometry
    transition = np.maximum(scale, 1e-6)
    top = np.clip(0.5 + dist / transition, 0.0, 1.0)
    bottom = np.clip(0.5 + (thickness_mm - dist) / transition, 0.0, 1.0)
    h, _ = shape
    yy = np.arange(h, dtype=np.float64)[:, None]
    # The seam's screen-space side. At the line itself the coverage is 0.5;
    # above it the face is not drawn even if a bad plane fit flipped `dist`.
    screen = np.clip(0.5 + yy - rows[None, :], 0.0, 1.0)
    alpha = np.minimum(np.minimum(top, bottom), screen) * valid
    return alpha.astype(np.float32)


# ---------------------------------------------------------------- the slab

# The edge profiles a slab can have, and their cross-sections. A profile cuts
# the slab's front corners: the top corner (an arc or a 45° chamfer) and, for
# the full bullnose and the eased edge, the bottom one.
PROFILES = ("square", "eased", "bevel", "half_bullnose", "full_bullnose")
EASED_RADIUS_MM = 3.0  # an eased edge: the corners just softened
BEVEL_MM = 10.0  # a bevel's chamfer (at most a third of the slab)


def profile_shape(profile: str | None, thickness_mm: float) -> tuple[str | None, float, float]:
    """The cross-section of a profile: (the top corner's cut: "arc", "chamfer" or
    None, its size in mm, the bottom corner's radius in mm)."""
    t = float(thickness_mm)
    if profile == "eased":
        r = min(EASED_RADIUS_MM, t / 2)
        return "arc", r, r
    if profile == "bevel":
        return "chamfer", min(BEVEL_MM, t / 3), 0.0
    if profile == "half_bullnose":
        return "arc", t / 2, 0.0
    if profile == "full_bullnose":
        return "arc", t / 2, t / 2
    return None, 0.0, 0.0


def profile_tone(phi_deg: np.ndarray, band_tone: float) -> np.ndarray:
    """How bright the slab's surface is at a normal angle (0 = the top, 90 = the
    face, 180 = the underside), as a share of the top's light.

    The face is `band_tone` (a shade darker than the top). Between the two the
    tone follows the turning surface, with a soft lift where a rounded or
    chamfered corner faces the light from above - that is what makes a rounded
    edge read as rounded. The underside of a full bullnose turns away from the
    light and gets darker.
    """
    phi = np.radians(np.asarray(phi_deg, np.float64))
    upper = 1.0 - (1.0 - band_tone) * (1.0 - np.cos(np.minimum(phi, np.pi / 2)))
    lower = band_tone - (band_tone - PROFILE_UNDERSIDE_TONE) * (1.0 - np.cos(np.maximum(phi - np.pi / 2, 0.0)))
    tone = np.where(phi <= np.pi / 2, upper, lower)
    lift = PROFILE_LIFT * np.exp(-((np.degrees(phi) - PROFILE_LIFT_DEG) / PROFILE_LIFT_WIDTH_DEG) ** 2)
    return (tone + lift).astype(np.float32)


SEAM_STRIP_PX = 3.0  # how far above the seam the top keeps its own outline
PROFILE_UNDERSIDE_TONE = 0.45  # the underside of a bullnose, as a share of the top
PROFILE_LIFT = 0.12  # the light a rounded corner catches, as a share of the top
PROFILE_LIFT_DEG = 35.0  # where on the turn it catches it (0 = the top)
PROFILE_LIFT_WIDTH_DEG = 15.0


def _arc_hit(oe, oz, de, dz, ce, cz, r, lo, hi):
    """Where the rays (oe, oz) + s (de, dz) enter a circle of radius r around
    (ce, cz), and the surface's normal angle there; inf where they miss the arc
    between the angles lo..hi (degrees)."""
    fe, fz = oe - ce, oz - cz
    A = de * de + dz * dz
    B = 2 * (fe * de + fz * dz)
    C = fe * fe + fz * fz - r * r
    disc = B * B - 4 * A * C
    with np.errstate(invalid="ignore"):
        s = (-B - np.sqrt(np.where(disc >= 0, disc, 0.0))) / (2 * A)
    pe, pz = oe + s * de - ce, oz + s * dz - cz
    phi = np.degrees(np.arctan2(-pe, -pz))
    ok = (disc >= 0) & (phi >= lo - 1e-6) & (phi <= hi + 1e-6)
    return np.where(ok, s, np.inf), phi


def _profile_hits(oe: float, oz: float, de: np.ndarray, dz: np.ndarray, thickness: float,
                  top_cut: str | None, size: float, bottom_r: float) -> np.ndarray:
    """The normal angle (degrees) where each ray first meets the slab, NaN where
    it misses it.

    In the slab's cross-section (e behind the front face, z below the top) the
    slab is e >= 0, 0 <= z <= thickness, with the profile's corners cut away.
    The slab is the same all along the arm, so a ray meets it where its
    projection into the cross-section meets the profile: a 2D problem, solved
    in closed form against each piece of the outline.
    """
    t = float(thickness)
    best = np.full(de.shape, np.inf)
    phi = np.full(de.shape, np.nan)

    def take(s, angle):
        better = np.isfinite(s) & (s > 0) & (s < best)
        best[better] = s[better]
        phi[better] = angle[better] if isinstance(angle, np.ndarray) else angle

    with np.errstate(divide="ignore", invalid="ignore"):
        # the flat top (z = 0), from where the top corner's cut ends
        s = -oz / dz
        e = oe + s * de
        take(np.where((dz > 0) & (e >= (size if top_cut else 0.0)), s, np.inf), 0.0)
        # the flat face (e = 0), between the corners' cuts
        s = -oe / de
        z = oz + s * dz
        take(np.where((de > 0) & (z >= (size if top_cut else 0.0)) & (z <= t - bottom_r), s, np.inf), 90.0)
        if top_cut == "chamfer":
            s = (size - oe - oz) / (de + dz)
            e = oe + s * de
            take(np.where((e >= 0) & (e <= size), s, np.inf), 45.0)
    if top_cut == "arc" and size > 0:
        s, angle = _arc_hit(oe, oz, de, dz, size, size, size, 0.0, 90.0)
        take(s, angle)
    if bottom_r > 0:
        s, angle = _arc_hit(oe, oz, de, dz, bottom_r, t - bottom_r, bottom_r, 90.0, 180.0)
        take(s, angle)
    return phi


def slab_face(top_normal: np.ndarray, top_distance: float, edge_normal: np.ndarray,
              edge_distance: float, cols: np.ndarray, shape, f: float, cx: float, cy: float,
              down: np.ndarray, thickness_mm: float, shift_mm: float = 0.0,
              profile: str | None = "square", band_tone: float = 0.8) -> dict | None:
    """One arm of a slab of this thickness and profile, its front moved `shift_mm`
    towards the camera (the overhang beyond the photo's own edge).

    Returns float32 maps at the picture's size:
    - "band": the face's coverage (the slab's thickness below the moved seam,
      anti-aliased like `band_alpha`; the full bullnose's bottom follows the
      curve);
    - "ext": the top's own surface between the photo's front edge and the moved
      one (zero without a shift);
    - "tone": the factor that turns the flat render (the top at 1, the face at
      `band_tone`) into the profile's light (1 where the profile changes nothing);
    - "scale": the millimetres one pixel covers on the face;
    - "seam": the pixels just above the photo's own seam (where the top must
      reach, so no line of the photo shows between the top and the face).

    The outline of the slab seen from above does not change with a rounded top
    corner (the top and the face together cover the same pixels); the profile
    is in the tone. Only the full bullnose's lower half moves the outline.
    """
    h, w = shape
    cols = np.asarray(cols, int)
    if not len(cols):
        return None
    d_face = float(edge_distance) - max(float(shift_mm), 0.0)
    rows_new = seam_rows(top_normal, top_distance, edge_normal, d_face, f, cx, cy, w)
    rows_old = seam_rows(top_normal, top_distance, edge_normal, float(edge_distance), f, cx, cy, w)
    seam = np.concatenate([rows_new[cols], rows_old[cols]])
    seam = seam[np.isfinite(seam)]
    if not len(seam):
        return None
    x0, x1 = int(cols.min()), int(cols.max()) + 1
    # The rows the slab can reach: the seams, and below them the thickness at the
    # coarsest scale along the arm (measured, then padded).
    probe = _band_geometry(top_normal, top_distance, edge_normal, d_face, cols, shape, f, cx, cy,
                           down, (max(int(np.floor(seam.min())) - 2, 0),
                                  min(int(np.ceil(seam.max())) + 3, h), x0, x1))
    if probe is None:
        return None
    _, pscale, pvalid, _ = probe
    pscale = pscale[pvalid] if pvalid.any() else pscale.ravel()
    min_scale = float(np.percentile(pscale, 5)) if len(pscale) else 1.0
    reach = int(np.ceil(float(thickness_mm) / max(min_scale, 1e-3))) + 6
    y0 = max(int(np.floor(seam.min())) - 6, 0)
    y1 = min(int(np.ceil(seam.max())) + reach, h)
    if y1 <= y0:
        return None
    win = (y0, y1, x0, x1)
    geometry = _band_geometry(top_normal, top_distance, edge_normal, d_face, cols, shape, f, cx, cy,
                              down, win)
    if geometry is None:
        return None
    dist, scale, valid, rows = geometry
    transition = np.maximum(scale, 1e-6)
    t = float(thickness_mm)
    top_edge = np.clip(0.5 + dist / transition, 0.0, 1.0)
    bottom_edge = np.clip(0.5 + (t - dist) / transition, 0.0, 1.0)
    yy = np.arange(y0, y1, dtype=np.float64)[:, None]
    screen = np.clip(0.5 + yy - rows[None, x0:x1], 0.0, 1.0)
    band = np.minimum(np.minimum(top_edge, bottom_edge), screen) * valid

    # The rays in the slab's cross-section: e (behind the moved front, mm) and z
    # (below the top, mm) are affine along each ray, so a ray is a 2D line with
    # one origin (the camera) and a direction per pixel.
    v = down - float(down @ edge_normal) * edge_normal
    v /= max(float(np.linalg.norm(v)), 1e-9)
    slope = float(top_normal @ v)
    xs = (np.arange(x0, x1, dtype=np.float64)[None, :] - cx) / f
    ys = (yy - cy) / f
    a = float(top_normal[0]) * xs + float(top_normal[1]) * ys + float(top_normal[2])
    b = float(edge_normal[0]) * xs + float(edge_normal[1]) * ys + float(edge_normal[2])
    oe, oz = -d_face, -float(top_distance) / slope
    de, dz = b, a / slope

    kind, size, bottom_r = profile_shape(profile, t)
    if bottom_r > 0:
        # The full bullnose: below its bottom corner's centre the face curves
        # away; a ray is on the slab while it passes within the corner's radius
        # of the centre (its outline is where it grazes the curve).
        ce, cz = bottom_r, t - bottom_r
        norm = np.sqrt(de * de + dz * dz)
        off = np.abs((ce - oe) * dz - (cz - oz) * de) / np.maximum(norm, 1e-12)
        hold = np.clip(0.5 + (bottom_r - off) / transition, 0.0, 1.0)
        band = np.where(dist > cz, band * hold, band)

    # The top's surface in front of the photo's own edge (the overhang's strip):
    # between the moved front (e = 0) and the old one (e = shift), on the top plane.
    ext = np.zeros_like(band)
    shift = max(float(shift_mm), 0.0)
    if shift > 0:
        with np.errstate(divide="ignore", invalid="ignore"):
            e_top = float(top_distance) * b / a - d_face
            dax, day = float(top_normal[0]) / f, float(top_normal[1]) / f
            dbx, dby = float(edge_normal[0]) / f, float(edge_normal[1]) / f
            gx = float(top_distance) * (dbx * a - b * dax) / (a * a)
            gy = float(top_distance) * (dby * a - b * day) / (a * a)
        e_scale = np.maximum(np.hypot(gx, gy), 1e-6)
        front = np.clip(0.5 + e_top / e_scale, 0.0, 1.0)
        back = np.clip(0.5 + (shift - e_top) / e_scale, 0.0, 1.0)
        # (the ray must meet the top's plane in front of the camera)
        ext = np.where(np.isfinite(e_top) & (float(top_distance) * a > 0) & valid,
                       np.minimum(front, back), 0.0)
        ext = np.minimum(ext, 1.0 - band)  # the face wins its own pixels

    # The profile's light: 2x2 rays per pixel near the corners; a pixel's factor
    # is the light its samples see over the light the flat render gave it.
    tone = np.ones_like(band)
    if kind is not None or bottom_r > 0:
        acc = np.zeros_like(band)
        n = np.zeros_like(band)
        curved = np.zeros(band.shape, bool)
        for sy in (-0.25, 0.25):
            for sx in (-0.25, 0.25):
                xs_s = xs + sx / f
                ys_s = ys + sy / f
                a_s = float(top_normal[0]) * xs_s + float(top_normal[1]) * ys_s + float(top_normal[2])
                b_s = float(edge_normal[0]) * xs_s + float(edge_normal[1]) * ys_s + float(edge_normal[2])
                phi = _profile_hits(oe, oz, b_s, a_s / slope, t, kind, size, bottom_r)
                hit = np.isfinite(phi)
                on_curve = hit & (phi > 0.5) & (np.abs(phi - 90.0) > 0.5)
                curved |= on_curve
                acc += np.where(hit, profile_tone(np.where(hit, phi, 0.0), band_tone), 0.0)
                n += hit
        flat = 1.0 + band * (band_tone - 1.0)  # what the top and the face were rendered at
        want = acc / np.maximum(n, 1.0)
        tone = np.where(curved & valid & (n > 0), want / np.maximum(flat, 1e-3), 1.0)

    def full(a_win: np.ndarray) -> np.ndarray:
        out = np.zeros((h, w), np.float32)
        out[y0:y1, x0:x1] = a_win
        return out

    tone_full = np.ones((h, w), np.float32)
    tone_full[y0:y1, x0:x1] = tone
    old = rows_old[None, x0:x1]
    seam_strip = valid & (yy >= old - SEAM_STRIP_PX) & (yy <= old + 0.5)
    return {"band": full(band), "ext": full(ext), "tone": tone_full,
            "scale": full(np.where(valid, scale, 0.0)), "seam": full(seam_strip) > 0}


def column_ranges(cols) -> list[list[int]]:
    """The columns a band covers, as ranges (the scan stores the arm's columns
    this way: a few hundred numbers would otherwise be a long list)."""
    cols = np.asarray(cols, int).ravel()
    if not len(cols):
        return []
    out = []
    start = int(cols[0])
    prev = start
    for c in cols[1:]:
        c = int(c)
        if c == prev + 1:
            prev = c
            continue
        out.append([start, prev])
        start = prev = c
    out.append([start, prev])
    return out


def clean_columns(cols, max_gap: int = 12, min_len: int = 15, min_frac: float = 0.3) -> np.ndarray:
    """An arm's columns without its strays: small gaps closed (a few columns an
    object hid), and the pieces far smaller than the arm dropped (points of the
    surface's boundary that happened to lie on the arm's line somewhere else -
    they drew a band nowhere near the arm)."""
    cols = np.unique(np.asarray(cols, int))
    if not len(cols):
        return cols
    pieces = []
    start = prev = int(cols[0])
    for c in cols[1:]:
        c = int(c)
        if c - prev - 1 > max_gap:
            pieces.append((start, prev))
            start = c
        prev = c
    pieces.append((start, prev))
    longest = max(b - a + 1 for a, b in pieces)
    keep = [(a, b) for a, b in pieces if b - a + 1 >= max(min_len, min_frac * longest)]
    if not keep:
        return np.empty(0, int)
    return np.concatenate([np.arange(a, b + 1) for a, b in keep])


def grow_columns(cols: np.ndarray, seam: np.ndarray, boundary: np.ndarray, taken: np.ndarray,
                 tol: float = 10.0, limit: int = 400) -> np.ndarray:
    """An arm's columns grown along its own seam: a column next to the arm joins
    it while the surface's front edge there is within `tol` px of the arm's seam
    (the straight run stops short where the lens bends the edge, near the
    picture's border) and no other arm has it."""
    cols = np.unique(np.asarray(cols, int))
    if not len(cols):
        return cols
    w = len(seam)
    out = set(int(c) for c in cols)
    for step, start in ((-1, int(cols.min())), (1, int(cols.max()))):
        c = start + step
        n = 0
        while 0 <= c < w and n < limit and not taken[c] and np.isfinite(seam[c])                 and np.isfinite(boundary[c]) and abs(boundary[c] - seam[c]) <= tol:
            out.add(c)
            c += step
            n += 1
    return np.array(sorted(out), int)


def corner_point(top_normal, top_distance: float, face_a, face_b):
    """The 3D point where the top's plane and two faces' planes meet (None when
    the faces are parallel or the point is behind the camera)."""
    A = np.stack([np.asarray(top_normal, np.float64), np.asarray(face_a[0], np.float64),
                  np.asarray(face_b[0], np.float64)])
    if abs(np.linalg.det(A)) < 1e-9:
        return None
    X = np.linalg.solve(A, np.array([float(top_distance), float(face_a[1]), float(face_b[1])]))
    return X if X[2] > 1e-6 else None


def clip_at_corner(cols: np.ndarray, x: float, slack: float = 40.0) -> np.ndarray | None:
    """An arm's columns ending exactly at a corner's column: cut where they run
    past it, filled where they stop short of it. None when the corner is not at
    one of the arm's ends (the two faces do not meet there)."""
    cols = np.unique(np.asarray(cols, int))
    if not len(cols):
        return None
    lo, hi = int(cols.min()), int(cols.max())
    xc = int(round(x))
    if abs(hi - x) <= slack and abs(hi - x) <= abs(lo - x):
        return np.union1d(cols[cols <= xc], np.arange(hi + 1, xc + 1))
    if abs(lo - x) <= slack:
        return np.union1d(cols[cols >= xc], np.arange(xc, lo))
    return None


def resample_line(cols: np.ndarray, rows: np.ndarray, n: int = MIN_FIT_PTS) -> tuple[np.ndarray, np.ndarray]:
    """The straight line through (column, row) points, as at least `n` evenly
    spaced points: a short or steep arm has few columns, but its line is exact."""
    xs, ys = np.asarray(cols, np.float64), np.asarray(rows, np.float64)
    keep = np.isfinite(xs) & np.isfinite(ys)
    xs, ys = xs[keep], ys[keep]
    if len(xs) < 2 or len(xs) >= n:
        return xs, ys
    c = np.array([xs.mean(), ys.mean()])
    _, _, vt = np.linalg.svd(np.column_stack([xs - c[0], ys - c[1]]), full_matrices=False)
    d = vt[0]
    t = (np.column_stack([xs - c[0], ys - c[1]]) @ d)
    s = np.linspace(t.min(), t.max(), n)
    return c[0] + s * d[0], c[1] + s * d[1]


def columns_from_ranges(ranges) -> np.ndarray:
    """The columns a list of ranges covers."""
    if not len(ranges):
        return np.empty(0, int)
    return np.concatenate([np.arange(int(a), int(b) + 1) for a, b in ranges])


# ---------------------------------------------------------------- the face


def front_boundary(support: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The surface's front edge in the picture: its lowest row per column.

    A worktop is seen from above, so its near edge is the lower boundary of its
    surface. Returns (columns, rows).
    """
    cols = np.nonzero(support.any(axis=0))[0]
    if not len(cols):
        return cols, np.empty(0, float)
    rows = support.shape[0] - 1 - np.argmax(support[::-1][:, cols], axis=0)
    return cols, rows.astype(float)


def straight_runs(pts: np.ndarray, rng) -> list[np.ndarray]:
    """The straight runs of an open polyline.

    A worktop's front edge is straight; an L-shaped one has one run per front
    face (they meet at the corner), so the runs are found one at a time: the
    line with the most points, then the next one.
    """
    runs: list[np.ndarray] = []
    rest = pts
    for _ in range(MAX_RUNS):
        if len(rest) < MIN_RUN_PTS:
            break
        best = None
        for _ in range(200):
            i, j = rng.choice(len(rest), 2, replace=False)
            p, d = rest[i], rest[j] - rest[i]
            n = float(np.linalg.norm(d))
            if n < 2 * RUN_TOL_PX:
                continue
            d /= n
            dist = np.abs((rest - p) @ np.array([-d[1], d[0]]))
            inl = dist < RUN_TOL_PX
            if best is None or int(inl.sum()) > int(best[0].sum()):
                best = (inl, p, d)
        if best is None or int(best[0].sum()) < MIN_RUN_PTS:
            break
        runs.append(rest[best[0]])
        rest = rest[~best[0]]
    return runs


def vertical_plane(pts: np.ndarray, down: np.ndarray, band: float):
    """A plane with a horizontal normal (a vertical face), fitted to `pts`.

    The points of a slab's edge are spread over its thickness and are noisy, so
    a free plane fit picks the thickness instead of the face. The gravity
    direction is known, so the normal is constrained to be horizontal: the
    points' gravity component is dropped and a line is fitted to what is left.

    Returns (normal, distance) or None when there is nothing to fit.
    """
    if len(pts) < MIN_FIT_PTS:
        return None
    h = pts - np.outer(pts @ down, down)  # the horizontal part of the points
    c = h.mean(0)
    try:
        _, _, vt = np.linalg.svd(h - c)
    except np.linalg.LinAlgError:
        return None
    normal = np.cross(vt[0], down)
    norm = np.linalg.norm(normal)
    if norm < 1e-9:
        return None
    normal = normal / norm
    d = float(normal @ c)
    if d < 0:
        normal, d = -normal, -d
    return normal, d


def face_from_boundary(rows: np.ndarray, cols: np.ndarray, top_normal: np.ndarray,
                       top_distance: float, f: float, cx: float, cy: float,
                       down: np.ndarray):
    """The vertical face along a front edge, from the edge itself.

    The boundary is back-projected onto the top's plane (which is well
    conditioned) and a vertical plane is fitted through those points: the depth
    is no help here, the face is seen edge-on.
    """
    if not len(rows):
        return None
    cols, rows = resample_line(cols, rows)  # a short arm's line is still exact
    ray = np.stack([(cols - cx) / f, (rows - cy) / f, np.ones_like(rows)], -1)
    cos = ray @ top_normal
    ok = np.isfinite(cos) & (np.abs(cos) > 1e-6)
    if int(ok.sum()) < MIN_FIT_PTS:
        return None
    pts = ray[ok] * (top_distance / cos[ok])[:, None]
    return vertical_plane(pts, down, 0.0)


def transfer(src, uv, dst) -> np.ndarray:
    """The coordinates on `dst` of the point (u, v) of `src` that lies on both
    planes: the tile grid's origin carried from one surface to another."""
    q = np.linalg.inv(dst.homography()) @ src.homography() @ np.array([uv[0], uv[1], 1.0])
    return q[:2] / q[2]


# ---------------------------------------------------------------- the corners


def corner_between(face_a, face_b, top_normal: np.ndarray, top_distance: float,
                   f: float, cx: float, cy: float, top_alpha=None) -> dict | None:
    """Where two front faces of the same worktop meet.

    The three planes (the top's and the two faces') meet in one point: the
    corner of the L.

    Whether it is an **inside** corner (the material wraps around it - the crease
    of a corner) or an **outside** one (the two faces stand away from each other
    - the lit corner of a peninsula) is decided by the material: a point just
    behind one of the faces is material at an inside corner (the material wraps)
    and empty at an outside one (the material is behind both). The faces' normals
    cannot tell them apart: at a right angle their dot product is zero either way.

    Returns {"point": (x, y), "inside": bool} in image pixels, or None when the
    planes do not meet in front of the camera.
    """
    n1, d1 = np.asarray(face_a[0], np.float64), float(face_a[1])
    n2, d2 = np.asarray(face_b[0], np.float64), float(face_b[1])
    A = np.stack([np.asarray(top_normal, np.float64), n1, n2])
    b = np.array([top_distance, d1, d2])
    if abs(np.linalg.det(A)) < 1e-9:
        return None
    X = np.linalg.solve(A, b)
    if X[2] <= 1e-6:
        return None
    # the faces' normals point away from the material: towards the camera
    if float(n1 @ (-X)) < 0:
        n1, d1 = -n1, -d1
    if float(n2 @ (-X)) < 0:
        n2, d2 = -n2, -d2
    x = f * X[0] / X[2] + cx
    y = f * X[1] / X[2] + cy
    inside = True
    if top_alpha is not None:
        # A point just behind the first face (and in front of the second): it is
        # material at an inside corner (the material wraps around the corner) and
        # empty at an outside one (there the material is behind both faces).
        q = X - 20.0 * n1 + 20.0 * n2
        qx = int(round(f * q[0] / q[2] + cx))
        qy = int(round(f * q[1] / q[2] + cy))
        h, w = top_alpha.shape
        inside = bool(0 <= qx < w and 0 <= qy < h and top_alpha[qy, qx])
    return {"point": (float(x), float(y)), "inside": inside}
