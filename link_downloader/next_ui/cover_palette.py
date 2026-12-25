"""Cover color extractor for Luma V4 optical halo fusion (PySide6 QImage).

Samples a cover image downscaled to 72x48 into 36 hue bins, mirrors the locked
Luma V3/V4 prototype weighting, and returns 3 cohesive hex swatches
``(c1, c2, c3)``. Zero third-party dependencies beyond PySide6.
"""

from __future__ import annotations

from collections import OrderedDict
from pathlib import Path

DEFAULT_PALETTE: tuple[str, str, str] = ("#F7C2E4", "#C6A8FC", "#87A8FF")
_MAX_CACHE = 64
_cache: OrderedDict[str, tuple[str, str, str]] = OrderedDict()


def _rgb_hex(rgb: tuple[float, float, float]) -> str:
    vals = [max(0, min(255, round(v))) for v in rgb]
    return f"#{vals[0]:02X}{vals[1]:02X}{vals[2]:02X}"


def _mix(a: tuple[float, float, float], b: tuple[float, float, float], f: float) -> tuple[float, float, float]:
    return (a[0] * (1.0 - f) + b[0] * f, a[1] * (1.0 - f) + b[1] * f, a[2] * (1.0 - f) + b[2] * f)


def extract_palette_from_qimage(image) -> tuple[str, str, str]:
    """Extract 3 harmonized halo hex colors from a Qt ``QImage``."""
    if image is None or image.isNull():
        return DEFAULT_PALETTE
    small = image.scaled(72, 48)
    w, h = small.width(), small.height()
    if w <= 0 or h <= 0:
        return DEFAULT_PALETTE

    bins = [[0.0, 0.0, 0.0, 0.0, i] for i in range(36)]  # [weight, r, g, b, idx]
    for y in range(h):
        for x in range(w):
            c = small.pixelColor(x, y)
            if c.alpha() < 150:
                continue
            r, g, b = c.red(), c.green(), c.blue()
            hi = max(r, g, b)
            lo = min(r, g, b)
            d = hi - lo
            if hi < 44 or lo > 224 or d < 14:
                continue
            if hi == r:
                hue = (g - b) / d
            elif hi == g:
                hue = (b - r) / d + 2.0
            else:
                hue = (r - g) / d + 4.0
            idx = int(round((hue * 60.0 + 360.0) / 10.0)) % 36
            wt = ((d / 120.0) ** 1.3) * (0.48 + hi / 255.0)
            bn = bins[idx]
            bn[0] += wt
            bn[1] += r * wt
            bn[2] += g * wt
            bn[3] += b * wt

    ranked = sorted((b for b in bins if b[0] > 0.0), key=lambda b: b[0], reverse=True)
    if not ranked:
        return DEFAULT_PALETTE

    def dist(a, b) -> int:
        delta = abs(a[4] - b[4])
        return min(delta, 36 - delta)

    a = ranked[0]
    b = (
        next((x for x in ranked if 4 <= dist(a, x) <= 9 and x[0] > a[0] * 0.055), None)
        or next((x for x in ranked if 2 <= dist(a, x) <= 8 and x[0] > a[0] * 0.045), None)
        or next((x for x in ranked if dist(a, x) > 8 and x[0] > a[0] * 0.48), None)
        or next((x for x in ranked if dist(a, x) == 1 and x[0] > a[0] * 0.09), None)
        or a
    )

    def tint(bucket, white: float) -> tuple[float, float, float]:
        wt = bucket[0]
        rgb = (bucket[1] / wt, bucket[2] / wt, bucket[3] / wt)
        lo = min(rgb)
        span = max(rgb) - lo
        if span <= 0.0:
            return (white, white, white)
        return tuple(white + (v - lo) / span * (252.0 - white) for v in rgb)  # type: ignore[return-value]

    def is_blue(bucket) -> bool:
        return 18 <= bucket[4] <= 27

    left_b, right_b = (b, a) if (is_blue(a) or (a[4] <= 5 and a[4] < b[4] < 7)) else (a, b)
    left = tint(left_b, 144.0)
    right = tint(right_b, 72.0)
    if a is b:
        left = tint(a, 178.0)
        right = tint(a, 64.0)
    center = tint(a, 125.0) if dist(a, b) > 9 else _mix(tint(left_b, 99.0), tint(right_b, 105.0), 0.52)
    return (_rgb_hex(left), _rgb_hex(center), _rgb_hex(right))


def extract_palette_from_file(path: str | Path) -> tuple[str, str, str]:
    """Load an image file into ``QImage`` and cache its 3-swatch halo palette."""
    key = str(path or "").strip()
    if not key:
        return DEFAULT_PALETTE
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    fp = Path(key)
    if not fp.is_file():
        return DEFAULT_PALETTE
    from PySide6.QtGui import QImage

    img = QImage(str(fp))
    palette = extract_palette_from_qimage(img)
    _cache[key] = palette
    while len(_cache) > _MAX_CACHE:
        _cache.popitem(last=False)
    return palette
