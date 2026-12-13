"""PS Vita texture sizing and format rules for Mother Russia Bleeds (Radical's docs/texture-subst.md).

Adapted from xob0t/rubinite-radical (MIT, (c) 2026 xob0t) tools/textures/rules.py for MRB's 2D sprite sheets and
1920x1080 backgrounds targeting the PS Vita's 960x544 display and 74 MiB CDRAM budget:
- Colour-grading LUTs (width == height^2 for 16/32/64) stay lossless RGBA8 at native size.
- Alpha8 / R8 textures stay A8 / R8 capped at 1024.
- Very small textures (< 4 px on a side, or small point-filtered UI/sprites <= 64x64) stay native RGBA8.
- Bilinear / painted textures and 1920x1080 screens cap at 1024 on the longer side (1:1 for the Vita's 960x544 screen),
  resampled with premultiplied Lanczos to power-of-two sides for hardware GXM DXT1 / DXT1A / DXT5 sampling.
- Point-filtered sprite sheets cap at 1024 on the longer side (promoted to 2048 on one axis for wide/tall sheets
  >= 2048 px, never emitting 2048x2048), using DXT1 (opaque), DXT1A (binary alpha), or DXT5 (partial alpha).
"""

import math
import numpy as np

VITA_MAX_TEXTURE = 1024
VITA_MAX_POINT_TEXTURE = 1024
VITA_MAX_POINT_WIDE = 2048
VITA_POINT_WIDE_MIN_SIDE = 2048
VITA_MAX_ALPHA8 = 1024
LOSSLESS_SMALL_POINT_PIXELS = 64 * 64
BINARY_PARTIAL = 0.001

TF_ALPHA8, TF_RGB24, TF_R8 = 1, 3, 63
LUT_SIDES = (16, 32, 64)
POINT = 0


def nearest_pot(n, limit):
    """Nearest power of two on a log scale, capped at limit."""
    return min(limit, 1 << max(0, round(math.log2(max(1, n)))))


def fit(width, height, size):
    """Scale to at most `size` on the longer side while preserving aspect ratio."""
    scale = min(1.0, size / max(width, height))
    return max(1, round(width * scale)), max(1, round(height * scale))


def pot(width, height, limit):
    cap = 1 << int(math.log2(limit))
    return nearest_pot(width, cap), nearest_pot(height, cap)


def resample(rgba, width, height, point=False):
    """Resample (h, w, 4) uint8 bottom-first RGBA to width x height."""
    from PIL import Image

    if rgba.shape[1] == width and rgba.shape[0] == height:
        return rgba
    if point:
        image = Image.fromarray(np.ascontiguousarray(rgba), "RGBA")
        image = image.resize((width, height), Image.Resampling.NEAREST)
        return np.ascontiguousarray(np.asarray(image))
    image = Image.fromarray(np.ascontiguousarray(rgba), "RGBA").convert("RGBa")
    image = image.resize((width, height), Image.Resampling.LANCZOS).convert("RGBA")
    return np.ascontiguousarray(np.asarray(image))


def alpha_kind(rgba):
    """'opaque', 'binary' (<= 0.1% partial alpha texels), or 'partial'."""
    a = rgba[..., 3]
    if (a == 255).all():
        return "opaque"
    visible = int((a > 0).sum())
    if visible and int(((a > 0) & (a < 255)).sum()) <= BINARY_PARTIAL * visible:
        return "binary"
    return "partial"


def _mips(w, h, wanted):
    if not wanted or (w & (w - 1)) or (h & (h - 1)):
        return 1
    return max(w, h).bit_length()


def decide(name, width, height, texture_format, mip_count, filter_mode, source=None):
    """Returns (format_name, stored_w, stored_h, mip_count, reason) for one Texture2D."""
    mips_wanted = mip_count > 1
    if height in LUT_SIDES and width == height * height and texture_format not in (TF_ALPHA8, TF_R8):
        return "RGBA8", width, height, 1, "lut"
    if texture_format in (TF_ALPHA8, TF_R8):
        w, h = fit(width, height, VITA_MAX_ALPHA8)
        fmt = "A8" if texture_format == TF_ALPHA8 else "R8"
        why = "alpha8-cap" if (w, h) != (width, height) else None
        return fmt, w, h, _mips(w, h, mips_wanted), why
    if min(width, height) < 4:
        return "RGBA8", width, height, _mips(width, height, mips_wanted), "small"
    if filter_mode == POINT and width * height <= LOSSLESS_SMALL_POINT_PIXELS:
        return "RGBA8", width, height, _mips(width, height, mips_wanted), "small-point"

    if filter_mode == POINT and max(width, height) >= VITA_POINT_WIDE_MIN_SIDE:
        cap = VITA_MAX_POINT_WIDE
    elif filter_mode == POINT:
        cap = VITA_MAX_POINT_TEXTURE
    else:
        cap = VITA_MAX_TEXTURE

    w, h = fit(width, height, cap)
    pw, ph = pot(w, h, cap)
    if pw == VITA_MAX_POINT_WIDE and ph == VITA_MAX_POINT_WIDE:
        pw = ph = VITA_MAX_POINT_TEXTURE
    if min(pw, ph) < 4:
        return "RGBA8", w, h, _mips(w, h, mips_wanted), "small"

    why = None
    if (pw, ph) != (width, height):
        why = "cap" if max(width, height) > cap else "pot"
    if texture_format == TF_RGB24:
        kind = "opaque"
    else:
        kind = alpha_kind(source) if source is not None else "partial"
    fmt = {"opaque": "DXT1", "binary": "DXT1A", "partial": "DXT5"}[kind]
    return fmt, pw, ph, _mips(pw, ph, mips_wanted), why
