"""Put a tiled marble texture onto a masked surface of a room photo."""
from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict

import cv2
import numpy as np

from . import config
from .geometry import Plane
from .texture import TiledTexture

REFLECTION_STRENGTH = {"polished": 0.16, "honed": 0.05, "matte": 0.0}
MAX_MIP_LEVELS = 7
MAX_ANISO_TAPS = 4  # samples along the footprint's major axis (MARBLE_MIP=aniso)
ANISO_RATIO_MIN = 1.5  # below this the surface is square to the camera: the two samplers agree
SRGB_GAMMA = 2.2
SHADING_BLUR_GROUTS = 2.0  # low-pass of decomposed shading, in grout widths on the plane
SHADING_MIN_GROUT_MM = 2.0  # grout width assumed for that when the layout has none
SHADING_MIN_BLUR_PX = 1.0
# Dark / bright lines thinner than this on the plane are the old surface's (grout, seams,
# bevels), which the decomposition can mistake for shading; they are filtered out.
SHADING_LINE_MM = 30.0
SHADING_CACHE_SIZE = 16  # surfaces whose decomposed lighting is kept between renders
FILL_MAX_PX = 192  # lighting under covered objects is filled on a grid this size (long side)
FILL_ITERS = 300  # relaxation steps of that fill (smooths it into the light around)
COVER_GROW_FRAC, MIN_COVER_GROW_PX = 0.01, 3  # covered objects grow by this (their rim and cast shadow)
# An object covering at least this share of a surface is the surface itself (a box, a
# column, a cabinet front the customer clads): it keeps its own light, its faces and edges.
# Not for a slab's face, which is laid over the cabinet below it (`object_is_surface`).
COVER_SELF_FRAC = 0.5


def _mip_pyramid(tex: np.ndarray) -> list[np.ndarray]:
    levels = [tex.astype(np.float32)]
    while len(levels) < MAX_MIP_LEVELS and min(levels[-1].shape[:2]) >= 8:
        prev = levels[-1]
        levels.append(
            cv2.resize(prev, (prev.shape[1] // 2, prev.shape[0] // 2), interpolation=cv2.INTER_AREA)
        )
    return levels


def plane_coords(plane: Plane, bbox: tuple[int, int, int, int], rotation_deg: float = 0.0,
                 offset_mm: tuple[float, float] = (0.0, 0.0)) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """The plane coordinates (u, v) in millimetres of every pixel of the bbox,
    and which of them are in front of the camera.

    `offset_mm` and `rotation_deg` move the plane's frame the way the tile grid
    is moved, so the coordinates are the ones the texture is sampled at.
    """
    x0, y0, x1, y1 = bbox
    H = plane.homography()
    Hinv = np.linalg.inv(H)
    xs, ys = np.meshgrid(np.arange(x0, x1, dtype=np.float64), np.arange(y0, y1, dtype=np.float64))
    w = Hinv[2, 0] * xs + Hinv[2, 1] * ys + Hinv[2, 2]
    # Pixels on the far side of the plane's horizon have the opposite w sign.
    c = H @ [plane.width_mm / 2, plane.height_mm / 2, 1.0]
    side = np.sign(Hinv[2] @ c)
    valid = w * side > 1e-12
    w = np.where(valid, w, side)
    u = (Hinv[0, 0] * xs + Hinv[0, 1] * ys + Hinv[0, 2]) / w
    v = (Hinv[1, 0] * xs + Hinv[1, 1] * ys + Hinv[1, 2]) / w
    du, dv = offset_mm
    if du or dv:
        u, v = u - du, v - dv
    if rotation_deg:
        a = np.radians(rotation_deg)
        u, v = u * np.cos(a) - v * np.sin(a), u * np.sin(a) + v * np.cos(a)
    return u, v, valid


def sample_plane(
    plane: Plane,
    texture: TiledTexture,
    shape: tuple[int, int],
    bbox: tuple[int, int, int, int],
    rotation_deg: float = 0.0,
    offset_mm: tuple[float, float] = (0.0, 0.0),
    mip: str | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Render the infinite tiled plane into the image region `bbox` (x0, y0, x1, y1).

    `offset_mm`: plane coordinates (u, v) of the tile grid's origin, i.e. where a joint
    corner lies (the grid rotates around it).

    `mip`: "tri" or "aniso" (the anisotropic sampler); None = the MARBLE_MIP switch.

    Returns (bgr float32 image of bbox size, valid bool mask, mm covered by
    each pixel). Uses inverse
    mapping with trilinear mip-mapping so far-away tiles don't shimmer/moiré.
    """
    u, v, valid = plane_coords(plane, bbox, rotation_deg, offset_mm)
    tx = u * texture.px_per_mm
    ty = v * texture.px_per_mm
    # The pixel's footprint on the texture: the two image axes and the lengths
    # they map to (texture pixels per image pixel).
    dtx_dy, dtx_dx = np.gradient(tx)
    dty_dy, dty_dx = np.gradient(ty)
    len_x = np.hypot(dtx_dx, dty_dx)
    len_y = np.hypot(dtx_dy, dty_dy)
    major_len = np.maximum(len_x, len_y)
    # The footprint is the parallelogram the two axes span; its width across the
    # major axis is its area over its length.
    area = np.abs(dtx_dx * dty_dy - dtx_dy * dty_dx)
    minor_w = area / np.maximum(major_len, 1e-9)
    pyramid = _mip_pyramid(texture.image)
    th, tw = texture.image.shape[:2]

    if (mip or config.mip_mode()) == "aniso":
        # The blur comes from the footprint's *minor* axis (the surface keeps its
        # detail across), and the texture is sampled along the major one. The
        # texel is never finer than the taps can cover, or the surface aliases.
        ratio = major_len / np.maximum(minor_w, 1e-9)
        n_taps = np.clip(np.ceil(ratio - 1e-6), 1, MAX_ANISO_TAPS)
        texel = np.maximum(minor_w, major_len / n_taps)
        level = np.clip(np.log2(np.maximum(texel, 1e-6)), 0, len(pyramid) - 1)
        valid &= np.isfinite(level)
        level = np.where(valid, level, 0)
        use_x = len_x >= len_y
        sx = np.where(use_x, dtx_dx, dtx_dy) / np.maximum(major_len, 1e-9)
        sy = np.where(use_x, dty_dx, dty_dy) / np.maximum(major_len, 1e-9)
        if float(np.median(ratio[valid])) > ANISO_RATIO_MIN:
            # the surface is seen at an angle: the isotropic sampler would blur it
            # across as much as along it
            out = _sample_aniso(pyramid, tx, ty, tw, th, level, sx, sy, texel, n_taps)
        else:
            # square to the camera: the two samplers agree, and this one is cheaper
            out = _sample_trilinear(pyramid, tx, ty, tw, th, level)
        return out, valid, major_len / texture.px_per_mm

    # Isotropic: the blur level comes from the longer axis, so a surface seen at
    # a grazing angle is blurred as much along it as across it.
    footprint = major_len
    level = np.clip(np.log2(np.maximum(footprint, 1e-6)), 0, len(pyramid) - 1)
    valid &= np.isfinite(level)
    level = np.where(valid, level, 0)

    out = _sample_trilinear(pyramid, tx, ty, tw, th, level)
    return out, valid, footprint / texture.px_per_mm


def _sample_trilinear(pyramid, tx, ty, tw, th, level):
    """One bilinear tap per mip level, blended between the two levels the
    fractional level falls between."""
    out = np.zeros((*tx.shape, 3), np.float32)
    lo = np.floor(level).astype(np.int32)
    frac = (level - lo).astype(np.float32)
    for li, lev in enumerate(pyramid):
        weight = np.where(lo == li, 1 - frac, 0) + np.where(lo + 1 == li, frac, 0)
        weight = weight.astype(np.float32)
        if not weight.any():
            continue
        lh, lw = lev.shape[:2]
        mx = np.mod(tx * (lw / tw), lw).astype(np.float32)
        my = np.mod(ty * (lh / th), lh).astype(np.float32)
        sampled = cv2.remap(lev, mx, my, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)
        out += sampled * weight[..., None]
    return out


def _sample_aniso(pyramid, tx, ty, tw, th, level, sx, sy, texel, n_taps):
    """The texture sampled along the footprint's major axis.

    `sx`, `sy` is that axis (unit, in texture coordinates), `texel` the size of a
    texel at `level` (in full-resolution texture pixels) and `n_taps` how many
    samples are taken along it. One tap (the isotropic result) when the footprint
    is square.
    """
    out = np.zeros((*tx.shape, 3), np.float32)
    lo = np.floor(level).astype(np.int32)
    frac = (level - lo).astype(np.float32)
    for li, lev in enumerate(pyramid):
        weight = np.where(lo == li, 1 - frac, 0) + np.where(lo + 1 == li, frac, 0)
        weight = weight.astype(np.float32)
        if not weight.any():
            continue
        lh, lw = lev.shape[:2]
        mx = np.mod(tx * (lw / tw), lw).astype(np.float32)
        my = np.mod(ty * (lh / th), lh).astype(np.float32)
        acc = np.zeros((*tx.shape, 3), np.float32)
        used = np.zeros(tx.shape, np.float32)
        for j in range(MAX_ANISO_TAPS):
            off = (j - (n_taps - 1) / 2.0) * texel * (lw / tw)
            ok = (j < n_taps).astype(np.float32)
            if not ok.any():
                continue
            sampled = cv2.remap(lev, (mx + off * sx).astype(np.float32),
                                (my + off * sy).astype(np.float32),
                                cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)
            acc += sampled * ok[..., None]
            used += ok
        out += (acc / np.maximum(used, 1.0)[..., None]) * weight[..., None]
    return out


def _masked_blur(L: np.ndarray, m: np.ndarray, sigma: float) -> np.ndarray:
    """Blur that ignores pixels outside the mask; downsamples for big sigmas."""
    k = max(1.0, sigma / 4)
    h, w = L.shape
    size = (max(1, round(w / k)), max(1, round(h / k)))
    Ls = cv2.resize(L * m, size, interpolation=cv2.INTER_AREA)
    ms = cv2.resize(m, size, interpolation=cv2.INTER_AREA)
    num = cv2.GaussianBlur(Ls, (0, 0), sigma / k)
    den = cv2.GaussianBlur(ms, (0, 0), sigma / k)
    out = num / np.maximum(den, 1e-4)
    return cv2.resize(out, (w, h), interpolation=cv2.INTER_LINEAR)


def _level_weights(pos: np.ndarray):
    """(level, weight map) for each level of a stack that the fractional level index
    `pos` (per pixel) uses, interpolating linearly between neighbouring levels."""
    lo = np.floor(pos).astype(np.int32)
    frac = (pos - lo).astype(np.float32)
    for i in range(int(lo.min()), int(lo.max()) + 2):
        wgt = np.where(lo == i, 1 - frac, 0) + np.where(lo + 1 == i, frac, 0)
        if wgt.any():
            yield i, wgt


def _plane_blur(
    L: np.ndarray,
    mask: np.ndarray,
    mm_per_px: np.ndarray,
    bbox: tuple[int, int, int, int],
    blur_mm: float,
    min_px: float,
) -> np.ndarray:
    """`L` blurred inside `mask` with a radius of `blur_mm` on the plane (at least
    `min_px` pixels), for the bbox: large near the camera, small far away.
    Implemented by blending a stack of blurs per pixel."""
    x0, y0, x1, y1 = bbox
    m = mask.astype(np.float32)
    diag = float(np.hypot(*mask.shape))
    want = np.clip(blur_mm / np.maximum(mm_per_px, 1e-6), min_px, max(min_px, 0.15 * diag))

    sigmas = [min_px]
    while sigmas[-1] < 0.15 * diag:
        sigmas.append(sigmas[-1] * 1.6)
    log_s = np.log(sigmas)
    pos = np.interp(np.log(want), log_s, np.arange(len(sigmas)))
    blurred = np.zeros(want.shape, np.float32)
    for i, wgt in _level_weights(pos):
        blurred += _masked_blur(L, m, sigmas[i])[y0:y1, x0:x1] * wgt
    return blurred


def _fill_covered(L: np.ndarray, known: np.ndarray, holes: np.ndarray) -> np.ndarray:
    """`L` (full image) with its `holes` pixels replaced by a smooth fill from the `known`
    pixels around them: the lighting the surface would have where an object lies on it.

    On a grid of at most FILL_MAX_PX: a wide normalised blur of the known values as the
    first guess, then relaxation (a Laplace fill) with the known values fixed, so the
    fill meets the light at the hole's edge without a seam and carries gradients and
    shadows across. Without known pixels the holes get the median of `L`."""
    if not holes.any():
        return L
    out = L.copy()
    if not known.any():
        out[holes] = float(np.median(L))
        return out
    ys, xs = np.nonzero(holes)
    h, w = L.shape
    span = max(int(np.ptp(ys)), int(np.ptp(xs))) + 1
    pad = max(8, span // 2)
    y0, y1 = max(0, ys.min() - pad), min(h, ys.max() + pad + 1)
    x0, x1 = max(0, xs.min() - pad), min(w, xs.max() + pad + 1)
    crop, k = L[y0:y1, x0:x1], known[y0:y1, x0:x1].astype(np.float32)
    if not k.any():
        out[holes] = float(np.median(L[known]))
        return out
    scale = min(1.0, FILL_MAX_PX / max(crop.shape))
    size = (max(1, round(crop.shape[1] * scale)), max(1, round(crop.shape[0] * scale)))
    ks = cv2.resize(k, size, interpolation=cv2.INTER_AREA)
    ls = cv2.resize(crop * k, size, interpolation=cv2.INTER_AREA) / np.maximum(ks, 1e-6)
    sigma = max(1.0, 0.5 * span * scale)
    num = cv2.GaussianBlur(ls * ks, (0, 0), sigma)
    den = cv2.GaussianBlur(ks, (0, 0), sigma)
    guess = np.where(den > 1e-4, num / np.maximum(den, 1e-6), float(np.median(L[known])))
    fixed = ks > 0.999
    x = np.where(fixed, ls, guess).astype(np.float32)
    for _ in range(FILL_ITERS):
        x = cv2.blur(x, (3, 3), borderType=cv2.BORDER_REPLICATE)
        x[fixed] = ls[fixed]
    fill = cv2.resize(x, (crop.shape[1], crop.shape[0]), interpolation=cv2.INTER_LINEAR)
    region = holes[y0:y1, x0:x1]
    out[y0:y1, x0:x1][region] = fill[region]
    return out


def shading_map(
    room_bgr: np.ndarray,
    mask: np.ndarray,
    mm_per_px: np.ndarray,
    bbox: tuple[int, int, int, int],
    blur_mm: float = 900.0,
    strength: float = 0.8,
    covered: np.ndarray | None = None,
    light_ref: np.ndarray | None = None,
) -> np.ndarray:
    """Low-frequency lighting of the original surface for the bbox, around 1
    (used when the room has no decomposed shading).

    The old surface pattern (tiles, grout, wood planks) must not leak into the
    lighting. Its size is constant on the plane, not in the image, so the blur
    radius is ~one tile in real-world mm.

    The light is normalised to the surface's own median, so the surface's own
    tone does not matter: a slab's face is lit like the top it belongs to (and
    `shading_gain` makes it a shade darker), not like the old concrete below it.
    `light_ref` (bool): the pixels whose median is the reference instead (the faces of
    one clad object share it, so a face in shade stays darker than the front).
    """
    L = np.log1p(cv2.cvtColor(room_bgr, cv2.COLOR_BGR2LAB)[..., 0].astype(np.float32))
    known = mask & ~covered if covered is not None else mask
    if covered is not None:
        L = _fill_covered(L, known, mask & covered)
    blurred = _plane_blur(L, mask, mm_per_px, bbox, blur_mm, 2.0)
    ref_px = light_ref if light_ref is not None and light_ref.any() else known
    ref = np.median(L[ref_px]) if ref_px.any() else np.log1p(128.0)
    s = np.exp((blurred - ref) * strength)
    return np.clip(s, 0.3, 1.6).astype(np.float32)


def _remove_lines(
    L: np.ndarray,
    mask: np.ndarray,
    mm_per_px: np.ndarray,
    bbox: tuple[int, int, int, int],
    line_mm: float,
    fill: float,
) -> np.ndarray:
    """`L` (full image) without dark and bright lines thinner than `line_mm` on the plane
    inside the bbox: a grey closing then opening with a square of that size, per pixel
    blended from a stack of sizes. Larger shadows keep their edges. Pixels outside
    `mask` count as `fill`, so other surfaces don't spread into this one."""
    x0, y0, x1, y1 = bbox
    want = np.clip(line_mm / np.maximum(mm_per_px, 1e-6), 1.0, 0.1 * float(np.hypot(*mask.shape)))
    on = mask[y0:y1, x0:x1]
    sizes = [1.0]
    while sizes[-1] < (want[on].max() if on.any() else 1.0):
        sizes.append(sizes[-1] * 1.6)
    pad = int(np.ceil(sizes[-1]))
    py0, px0 = max(0, y0 - pad), max(0, x0 - pad)
    crop = np.where(mask, L, fill)[py0:min(L.shape[0], y1 + pad), px0:min(L.shape[1], x1 + pad)]
    inner = (slice(y0 - py0, y1 - py0), slice(x0 - px0, x1 - px0))

    pos = np.interp(np.log(want), np.log(sizes), np.arange(len(sizes)))
    out = np.zeros(want.shape, np.float32)
    for i, wgt in _level_weights(pos):
        k = int(round(sizes[i])) | 1
        if k <= 1:
            level = crop
        else:
            kernel = np.ones((k, k), np.uint8)
            level = cv2.morphologyEx(cv2.morphologyEx(crop, cv2.MORPH_CLOSE, kernel), cv2.MORPH_OPEN, kernel)
        out += level[inner] * wgt
    res = L.copy()
    res[y0:y1, x0:x1] = out
    return res


def decomposed_shading_map(
    shading: np.ndarray,
    mask: np.ndarray,
    mm_per_px: np.ndarray,
    bbox: tuple[int, int, int, int],
    blur_mm: float,
    covered: np.ndarray | None = None,
    light_ref: np.ndarray | None = None,
) -> np.ndarray:
    """Lighting of the surface from the room's intrinsic shading (linear, full image),
    for the bbox, as a factor on the tile's sRGB colour: 1 at the surface's median.

    The decomposition keeps most of the old pattern out; what it takes for shading are
    mainly thin lines (old grout, seams), removed below `SHADING_LINE_MM`, and noise,
    removed by a mild low-pass (`blur_mm` on the plane, ~ a couple of grout widths).
    Shadows keep their edges. `covered` pixels (an object the tile is laid over) take
    their lighting from the surface around (`_fill_covered`), not from the object.
    `light_ref` (bool): the pixels whose median is 1 instead of the surface's own (the
    faces of one clad object: lit from one reference, a side in shade stays darker)."""
    x0, y0, x1, y1 = bbox
    on = mask[y0:y1, x0:x1]
    if on.any():  # the bbox's other pixels need no wider filters than the surface's
        mm_per_px = np.clip(mm_per_px, mm_per_px[on].min(), mm_per_px[on].max())
    L = np.log(np.maximum(shading.astype(np.float32), 1e-4))
    known = mask & ~covered if covered is not None else mask
    if covered is not None:
        L = _fill_covered(L, known, mask & covered)
    ref_px = light_ref if light_ref is not None and light_ref.any() else known
    ref = float(np.median(L[ref_px])) if ref_px.any() else 0.0
    L = _remove_lines(L, mask, mm_per_px, bbox, SHADING_LINE_MM, ref)
    blurred = _plane_blur(L, mask, mm_per_px, bbox, blur_mm, SHADING_MIN_BLUR_PX)
    s = np.exp((blurred - ref) / SRGB_GAMMA)  # linear light ratio -> sRGB factor
    return np.clip(s, 0.3, 1.6).astype(np.float32)


_shading_cache: OrderedDict = OrderedDict()
_shading_cache_lock = threading.Lock()


def _cached_shading_map(shading, shading_key, mask, plane: Plane, mm_per_px, bbox, blur_mm,
                        covered: np.ndarray | None = None, gain: float = 1.0,
                        light_ref: np.ndarray | None = None) -> np.ndarray:
    """`decomposed_shading_map`, cached by (shading_key, surface, blur). The surface is
    identified by its mask's bytes and its plane (which alone sets `mm_per_px`: tile
    rotation and offset don't change it). The gain is part of the key: a slab's face is
    lit a shade darker than the top it belongs to."""
    if shading_key is None:
        return decomposed_shading_map(shading, mask, mm_per_px, bbox, blur_mm, covered, light_ref) * gain
    digest = hashlib.blake2b(np.packbits(mask).tobytes(), digest_size=16)
    if covered is not None:
        digest.update(np.packbits(covered).tobytes())
    if light_ref is not None:
        digest.update(b"ref")
        digest.update(np.packbits(light_ref).tobytes())
    digest.update(f"{gain:.4f}".encode())
    surface = digest.hexdigest()
    key = (shading_key, surface, plane.quad.tobytes(), plane.width_mm, plane.height_mm, bbox, blur_mm)
    with _shading_cache_lock:
        if key in _shading_cache:
            _shading_cache.move_to_end(key)
            return _shading_cache[key]
    out = decomposed_shading_map(shading, mask, mm_per_px, bbox, blur_mm, covered, light_ref) * gain
    with _shading_cache_lock:
        _shading_cache[key] = out
        while len(_shading_cache) > SHADING_CACHE_SIZE:
            _shading_cache.popitem(last=False)
    return out


def reflection_layer(room_bgr: np.ndarray, mask: np.ndarray, strength: float) -> tuple[np.ndarray, np.ndarray]:
    """Mirror whatever stands on the surface's far edge, fading with distance."""
    h, w = mask.shape
    cols = mask.any(0)
    top = np.where(cols, mask.argmax(0), h).astype(np.float32)
    if cols.sum() > 5:
        top = cv2.medianBlur(top.reshape(1, -1).astype(np.float32), 5).ravel()
    ys = np.arange(h, dtype=np.float32)[:, None]
    src_y = 2 * top[None, :] - ys
    src_x = np.broadcast_to(np.arange(w, dtype=np.float32)[None, :], (h, w)).copy()
    refl = cv2.remap(room_bgr, src_x, src_y.astype(np.float32), cv2.INTER_LINEAR,
                     borderMode=cv2.BORDER_REPLICATE)
    refl = cv2.GaussianBlur(refl, (0, 0), 2.5).astype(np.float32)
    dist = np.clip(ys - top[None, :], 0, None)
    alpha = strength * np.exp(-dist / (0.3 * h)) * (src_y >= 0)
    return refl, alpha.astype(np.float32)


def edge_light_params(kind: str, top_alpha: np.ndarray | None) -> tuple[np.ndarray | None, float]:
    """How a surface is lit: a slab's front face a shade darker than the top.

    Every surface is lit to its own median, so a face and its top end up the same
    tone and the edge does not read. A face is a shade darker.

    Nothing changes while the slab edge is switched off.
    """
    if not config.slab_edge_enabled():
        return None, 1.0
    if kind == "counter_edge" and top_alpha is not None:
        return None, config.EDGE_BAND_TONE
    return None, 1.0


def apply_edge_lighting(out: np.ndarray, surf, alpha: np.ndarray,
                         tiled: np.ndarray | None = None, corners: list | None = None,
                         overhang_mm: float = 0.0, profile: str | None = None,
                         mm_per_px: np.ndarray | None = None,
                         tone: np.ndarray | None = None) -> np.ndarray:
    """The light on a slab's front edge: the profile's light, the hairline under
    the slab, the corner where two arms meet and the shadow the slab casts on the
    base below (see `edge_lighting`).

    `tone` is the profile's light (`slab_edge.slab_face`); `mm_per_px` the
    millimetres a pixel covers on the face (the quad's centre when not given).
    """
    if not config.slab_edge_enabled():
        return out
    if mm_per_px is None:
        mm_per_px = np.full(alpha.shape, local_scale(surf.plane), np.float32)
    return edge_lighting(out, alpha, mm_per_px, profile=profile,
                         shadow_allowed=None if tiled is None else ~tiled,
                         corners=corners, overhang_mm=overhang_mm, tone=tone)


def local_scale(plane: Plane) -> float:
    """The millimetres one image pixel covers at the plane's centre.

    The scale changes quickly towards a quad's edges (it is a projective map), so
    it is measured in the middle, where the quad is.
    """
    H = plane.homography()
    Hinv = np.linalg.inv(H)
    cx, cy = plane.quad.mean(axis=0)

    def uv(px, py):
        q = Hinv @ np.array([px, py, 1.0])
        return q[:2] / q[2]

    u0, v0 = uv(cx, cy)
    u1, v1 = uv(cx + 1, cy)
    u2, v2 = uv(cx, cy + 1)
    return float(np.hypot(u1 - u0, v1 - v0) + np.hypot(u2 - u0, v2 - v0)) / 2.0


def edge_lighting(out: np.ndarray, band: np.ndarray, mm_per_px: np.ndarray,
                  profile: str | None = None, shadow_allowed: np.ndarray | None = None,
                  corners: list | None = None, overhang_mm: float = 0.0,
                  tone: np.ndarray | None = None) -> np.ndarray:
    """The light on a slab's front edge: the profile's light, the hairline under
    the slab, the corners and the shadow the slab casts on what is below it.

    A slab reads as a slab by its *tone*, not by its height: the face is darker
    than the top, a rounded or chamfered corner turns from the top's light to the
    face's, and the slab casts a shadow on the base below. All of it is placed
    from the band's own outline (its top row, its bottom row) and the local
    scale, so it does not move when the tile changes.

    `band`: the band's alpha (the slab's face). `mm_per_px`: the millimetres one
    image pixel covers there. `shadow_allowed`: the pixels the shadow may fall on
    (the ones no surface is tiled on). `tone`: the profile's light, a factor per
    pixel (`slab_edge.slab_face`; the profile itself is in it - `profile` is kept
    for callers that pass it and changes nothing on its own). `corners`: where
    two arms of the worktop meet - an inside corner gets a dark crease, an
    outside corner a lit one. `overhang_mm`: how far the slab reaches over its
    base - the deeper it reaches, the deeper the shadow under it.
    """
    mask = band >= 0.5
    if not mask.any():
        return out
    h, w = mask.shape
    cols = np.nonzero(mask.any(axis=0))[0]
    if not len(cols):
        return out
    scale = float(np.median(mm_per_px[mask]))  # millimetres per image pixel on the band
    if not np.isfinite(scale) or scale <= 1e-6:
        return out
    top_row = np.argmax(mask[:, cols], axis=0)
    bot_row = h - 1 - np.argmax(mask[::-1][:, cols], axis=0)

    img = out.astype(np.float32)
    # The profile: a rounded or chamfered corner turns from the top's light to
    # the face's (and a bullnose's underside away from the light).
    if tone is not None:
        img *= tone[..., None]
    # The hairline under the slab: the shadow its own thickness makes.
    for c, b in zip(cols, bot_row):
        img[b, c] *= config.EDGE_HAIRLINE_GAIN
    # Where two arms of the worktop meet: a dark crease inside, a lit corner outside.
    for corner in corners or []:
        x, y = corner["point"]
        c = int(round(x))
        if not 0 <= c < w:
            continue
        near = np.nonzero(np.abs(cols - c) <= 1)[0]
        if not len(near):
            continue
        t = int(top_row[near[0]])
        b = int(bot_row[near[-1]])
        if b <= t:
            continue
        if corner["inside"]:
            img[t:b + 1, c] *= config.EDGE_CREASE_GAIN
        else:
            img[t:b + 1, c] *= (1.0 + config.EDGE_CORNER_GAIN)
    # The shadow on what is below: strongest at the slab, fading away. How far the
    # slab reaches over its base decides how deep the shadow is.
    shadow_mm = min(config.EDGE_SHADOW_MM + config.EDGE_SHADOW_PER_OVERHANG * max(overhang_mm, 0.0),
                    config.EDGE_SHADOW_MAX_MM)
    sh_px = int(round(shadow_mm / scale))
    if sh_px > 0:
        shadow = np.zeros((h, w), np.float32)
        for c, b in zip(cols, bot_row):
            n = min(sh_px, h - b - 1)
            if n > 0:
                shadow[b + 1:b + 1 + n, c] = np.linspace(1.0, 0.0, n)
        if shadow_allowed is not None:
            shadow *= shadow_allowed
        img *= (1.0 - config.EDGE_SHADOW_OPACITY * shadow)[..., None]
    return np.clip(img, 0, 255).astype(np.uint8)


def render_surface(
    room_bgr: np.ndarray,
    mask: np.ndarray,
    plane: Plane,
    texture: TiledTexture,
    finish: str = "polished",
    rotation_deg: float = 0.0,
    offset_mm: tuple[float, float] = (0.0, 0.0),
    shading: np.ndarray | None = None,
    grout_mm: float = 2.0,
    shading_key=None,
    covered: np.ndarray | None = None,
    shading_gain: float = 1.0,
    object_is_surface: bool = True,
    light_ref: np.ndarray | None = None,
    reflect: bool = True,
) -> np.ndarray:
    """`mask`: bool (its edge is softened by a 0.8 px blur) or a float alpha 0..1, used
    as is (e.g. a room scan's surface alpha, already anti-aliased and cut around objects).

    `shading`: the room's intrinsic shading (float (h, w), `intrinsic.py`); lights the
    tile instead of the blurred luminance of the old surface. `grout_mm` sizes its
    low-pass. `shading_key` (hashable, e.g. room id + the shading file's version)
    identifies `shading`: with it the surface's lighting is cached in process, so a
    tile switch on the same surface skips that work. `covered` (bool): pixels where the
    photo shows an object the tile is laid over (the user added it to the surface); their
    lighting is filled in from the surface around, so the object does not show through -
    unless the object is most of the surface (`COVER_SELF_FRAC`): then the tile is laid on
    the object itself and takes its light (`object_is_surface`; off for a slab's face,
    which is laid in front of the cabinet, never on it).
    `light_ref` (bool, photo size): the pixels whose light is 1, instead of the
    surface's own; the faces of one clad object pass the whole object, so they keep
    their relative brightness. `reflect=False`: no mirror image on a glossy tile (it
    mirrors the photo beyond the surface's far edge - right for a floor; on a face of a
    clad object it mirrored the bare wall above the object and bleached the face).
    `shading_gain`: how much light the surface gets (a slab's front face is a shade
    darker than the top it belongs to)."""
    if np.issubdtype(mask.dtype, np.floating):
        soft = np.clip(mask.astype(np.float32), 0.0, 1.0)
        mask = soft >= 0.5  # where the original surface's lighting and reflections are read
        support = soft > 0
        if not mask.any():
            mask = support
    else:
        soft = None
        mask = support = mask.astype(bool)
    h, w = mask.shape
    if not support.any():
        return room_bgr.copy()
    if light_ref is not None:
        light_ref = light_ref.astype(bool)
    if covered is not None:
        covered = covered.astype(bool) & mask
        if covered.any():  # an object's rim and cast shadow are outside its label, and print too
            r = max(MIN_COVER_GROW_PX, round(COVER_GROW_FRAC * min(h, w)))
            disk = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
            covered = cv2.dilate(covered.astype(np.uint8), disk).astype(bool) & mask
        if not covered.any() or covered.all() or (
                object_is_surface and covered.sum() >= COVER_SELF_FRAC * mask.sum()):
            covered = None  # nothing on it, or the object is what is being tiled
    ys, xs = np.nonzero(support)
    pad = 3
    bbox = (max(0, xs.min() - pad), max(0, ys.min() - pad), min(w, xs.max() + pad + 1), min(h, ys.max() + pad + 1))
    x0, y0, x1, y1 = bbox

    marble, valid, mm_per_px = sample_plane(plane, texture, (h, w), bbox, rotation_deg, offset_mm)
    mode = config.shading_mode()
    if mode == "flat":
        pass  # the diagnostic: the tile is lit evenly, without the room's light
    elif shading is not None and shading.shape == (h, w):
        blur_mm = SHADING_BLUR_GROUTS * max(grout_mm, SHADING_MIN_GROUT_MM)
        if mode == "lowfreq":
            # A hard low-pass: the old pattern's residue cannot survive it, and
            # the tile's own contrast does.
            blur_mm = max(blur_mm, config.SHADING_LOWFREQ_FRAC * min(h, w)
                          * float(np.median(mm_per_px)))
        factor = _cached_shading_map(shading, shading_key, mask, plane, mm_per_px, bbox, blur_mm,
                                     covered, gain=shading_gain, light_ref=light_ref)
        marble *= factor[..., None]
    else:
        factor = shading_map(room_bgr, mask, mm_per_px, bbox, covered=covered, light_ref=light_ref)
        marble *= (factor * shading_gain)[..., None]

    strength = REFLECTION_STRENGTH.get(finish, 0.0) * config.gloss_multiplier()
    if strength > 0 and reflect:
        refl, ra = reflection_layer(room_bgr, mask, strength)
        ra = ra[y0:y1, x0:x1, None]
        # Additive-ish blend: reflections brighten, they never paint over veins fully.
        marble = marble * (1 - ra) + np.maximum(refl[y0:y1, x0:x1], marble) * ra

    if soft is None:
        alpha = cv2.GaussianBlur(mask[y0:y1, x0:x1].astype(np.float32), (0, 0), 0.8) * valid
    else:
        alpha = soft[y0:y1, x0:x1] * valid
    alpha = alpha[..., None]
    out = room_bgr.astype(np.float32).copy()
    out[y0:y1, x0:x1] = out[y0:y1, x0:x1] * (1 - alpha) + marble * alpha
    return np.clip(out, 0, 255).astype(np.uint8)
