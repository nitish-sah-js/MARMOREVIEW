"""How sharp is the tile, compared with its own texture?

When a surface looks soft, the question is not "is it sharp?" but "is the render
losing the slab's detail, or is the slab soft?" A marble's veining is soft and
a graphic tile is not, so comparing a marble against a graphic says nothing. The
comparison has to be against *the same texture*, resampled to the density the
surface is rendered at.

Three energies per region (the RMS of the Laplacian over the region's pixels -
the classic sharpness measure):

- `E_render` - the composed render (the texture, lit, with the reflection).
- `E_ref` - the same texture sampled as sharply as the surface can be sampled
  without aliasing (the anisotropic sampler). This is the ceiling.
- `E_iso` - the same texture sampled the isotropic way (today's sampler).

And from them:

- `ratio` = E_render / E_ref - the headline: how much of the slab's detail
  survived into the picture.
- `r_mip` = E_iso / E_ref - what the mip choice costs, measured without any
  lighting in the way.
- `r_lighting` = E_render / E_iso - what the lighting and the reflection cost.
- `source_control` = E_ref at the region's density / the texture's own energy -
  what the *source* costs. No renderer can beat it: a slab photographed at
  0.3 px/mm has no detail to show at 1 px/mm.

The regions are the surface's pixels split by how far along the surface they
are (the plane's v axis): the near end, the middle and the far end of a
worktop.
"""
from __future__ import annotations

import cv2
import numpy as np

from . import render
from .geometry import Plane
from .texture import TiledTexture


def laplacian_energy(gray: np.ndarray, mask: np.ndarray) -> float:
    """The RMS of the Laplacian over `mask` (0 if the mask is empty)."""
    m = mask.astype(np.float32)
    n = float(m.sum())
    if n < 1:
        return 0.0
    lap = cv2.Laplacian(gray.astype(np.float32), cv2.CV_32F, ksize=3)
    return float(np.sqrt(float((lap * lap * m).sum()) / n))


def _gray(img: np.ndarray) -> np.ndarray:
    if img.dtype == np.uint8:
        return cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).astype(np.float32)
    return (0.114 * img[..., 0] + 0.587 * img[..., 1] + 0.299 * img[..., 2]).astype(np.float32)


def _thirds(plane: Plane, alpha: np.ndarray, texture: TiledTexture, bbox, thirds: int,
            depth: np.ndarray | None) -> list[np.ndarray]:
    """The surface's pixels split into `thirds` parts: the near end, the middle
    and the far end of a worktop.

    `depth`: the distance from the camera to each pixel (the room's own points),
    which is the honest split. Without one, the slab's magnification is used:
    the near end of a worktop shows the biggest detail, the far end the smallest.
    """
    ys, xs = np.nonzero(alpha >= 0.5)
    if not len(ys):
        return []
    if depth is not None and depth.shape == alpha.shape:
        key = depth[ys, xs]
    else:
        _, minor = _footprint(plane, bbox, texture)
        key = minor[ys, xs]
    order = np.argsort(key)
    bounds = np.linspace(0, len(order), thirds + 1).astype(int)
    out = []
    for i in range(thirds):
        sel = order[bounds[i]:bounds[i + 1]]
        m = np.zeros(alpha.shape, bool)
        m[ys[sel], xs[sel]] = True
        out.append(m)
    return out


def native_energy(texture: TiledTexture) -> float:
    """The texture's own energy, at its own resolution: the most detail it has."""
    gray = _gray(texture.image.astype(np.float32))
    return laplacian_energy(gray, np.ones(gray.shape, bool))


def structure(gray: np.ndarray, mask: np.ndarray) -> float:
    """The relative high-frequency content of an image: its Laplacian energy over
    its own mean squared.

    Dimensionless, so a texture (0-255) and a shading map (around 1) can be
    compared: it says how much structure each of them carries.
    """
    m = mask.astype(np.float32)
    n = float(m.sum())
    if n < 1:
        return 0.0
    mean = float((gray * m).sum()) / n
    if abs(mean) < 1e-9:
        return 0.0
    lap = cv2.Laplacian(gray.astype(np.float32), cv2.CV_32F, ksize=3)
    return float(np.sqrt(float((lap * lap * m).sum()) / n) / abs(mean))


def _footprint(plane: Plane, bbox: tuple[int, int, int, int], texture: TiledTexture):
    """The per-pixel footprint on the texture: its length along the two axes, its
    width across the surface and its anisotropy.

    The texture pixels per image pixel: above 1 the slab is magnified (its detail
    spread over more pixels than it has), below 1 it is minified.
    """
    u, v, _ = render.plane_coords(plane, bbox)
    tx = u * texture.px_per_mm
    ty = v * texture.px_per_mm
    dtx_dy, dtx_dx = np.gradient(tx)
    dty_dy, dty_dx = np.gradient(ty)
    len_x = np.hypot(dtx_dx, dty_dx)
    len_y = np.hypot(dtx_dy, dty_dy)
    major = np.maximum(len_x, len_y)
    area = np.abs(dtx_dx * dty_dy - dtx_dy * dty_dx)
    minor = area / np.maximum(major, 1e-9)
    return major, minor


def measure(render_bgr: np.ndarray, alpha: np.ndarray, plane: Plane, texture: TiledTexture,
            bbox: tuple[int, int, int, int] | None = None, thirds: int = 3,
            shading: np.ndarray | None = None, depth: np.ndarray | None = None) -> dict:
    """The sharpness of the render over the surface, against the texture.

    `alpha`: the surface's alpha (its pixels are the region). `bbox`: the region
    to render (the surface's own, by default). `shading`: the room's lighting
    map, to see how much structure it carries (the old pattern's residue).

    The numbers per region:

    - `sampling_keep` = E_iso / E_ref - the tile's own detail that survives the
      sampling. The mip's cost, with no lighting in the way.
    - `magnification` - the texture's pixels per image pixel: above 1 the slab
      is *magnified* (its detail spread over more pixels than it has), below 1
      it is minified (the mip has to blur it).
    - `shading_structure` / `tile_structure` - how much structure the lighting
      and the tile carry, so the old pattern's residue can be seen.
    - `ratio` = E_render / E_ref - the picture's high-frequency content against
      the ceiling. Above 1 means the lighting's own structure (the old pattern)
      is what the eye picks up, not the tile.
    """
    if bbox is None:
        ys, xs = np.nonzero(alpha >= 0.5)
        if not len(ys):
            return {}
        pad = 3
        bbox = (max(0, int(xs.min()) - pad), max(0, int(ys.min()) - pad),
                min(alpha.shape[1], int(xs.max()) + pad + 1), min(alpha.shape[0], int(ys.max()) + pad + 1))
    shape = alpha.shape
    masks = _thirds(plane, alpha, texture, bbox, thirds, depth)
    x0, y0, x1, y1 = bbox
    # The sampled references are the bbox's size; the render is cropped to it.
    gray_render = _gray(render_bgr[y0:y1, x0:x1])
    ref, _, footprint = render.sample_plane(plane, texture, shape, bbox, mip="aniso")
    iso, _, _ = render.sample_plane(plane, texture, shape, bbox, mip="tri")
    gray_ref = _gray(ref)
    gray_iso = _gray(iso)
    gray_shading = None
    if shading is not None and shading.shape == shape:
        gray_shading = shading[y0:y1, x0:x1].astype(np.float32)
    major, minor = _footprint(plane, bbox, texture)
    e_native = native_energy(texture)

    out = {"native_energy": e_native, "regions": {}}
    names = ["near", "mid", "far"] if thirds == 3 else [f"r{i}" for i in range(thirds)]
    for name, m in zip(names, masks):
        m = m[y0:y1, x0:x1]
        # The Laplacian needs a little room: the mask's own edge would count.
        inner = cv2.erode(m.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
        if inner.sum() < 50:
            inner = m
        e_render = laplacian_energy(gray_render, inner)
        e_ref = laplacian_energy(gray_ref, inner)
        e_iso = laplacian_energy(gray_iso, inner)
        region = {
            "pixels": int(inner.sum()),
            "e_render": e_render,
            "e_ref": e_ref,
            "e_iso": e_iso,
            "ratio": (e_render / e_ref) if e_ref > 1e-6 else 0.0,
            "sampling_keep": (e_iso / e_ref) if e_ref > 1e-6 else 0.0,
            "density": float(np.median(minor[inner])) if inner.any() else 0.0,
            "anisotropy": float(np.median(major[inner] / np.maximum(minor[inner], 1e-9))) if inner.any() else 0.0,
            "tile_structure": structure(gray_ref, inner),
        }
        if gray_shading is not None:
            s_struct = structure(gray_shading, inner)
            region["shading_structure"] = s_struct
            total = region["tile_structure"] + s_struct
            region["residue_share"] = (s_struct / total) if total > 1e-9 else 0.0
        out["regions"][name] = region
    return out
