"""Thread-safe QQuickImageProvider for real cover caches with procedural fallback art."""

from __future__ import annotations

import hashlib
import threading
from collections import OrderedDict

from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtQuick import QQuickImageProvider

from .tokens import FONT_FAMILIES, SOURCE_ACCENTS


class StageImageProvider(QQuickImageProvider):
    """Serves immutable QImage copies pushed safely from GUI thread (resolves open point #7)."""

    def __init__(self, *, max_covers: int = 32) -> None:
        super().__init__(QQuickImageProvider.ImageType.Image)
        self._lock = threading.Lock()
        self._max_covers = max(1, int(max_covers))
        self._cache: OrderedDict[str, QImage] = OrderedDict()

    def put_image(self, cover_key: str, image: QImage | None) -> None:
        if not cover_key:
            return
        with self._lock:
            if image is None or image.isNull():
                self._cache.pop(cover_key, None)
            else:
                # Deep immutable copy safe for Qt Quick render thread reads
                self._cache[cover_key] = image.copy()
                self._cache.move_to_end(cover_key)
                while len(self._cache) > self._max_covers:
                    self._cache.popitem(last=False)

    def clear(self, *, keep: set[str] | frozenset[str] = frozenset()) -> None:
        with self._lock:
            if not keep:
                self._cache.clear()
            else:
                for key in list(self._cache):
                    if key not in keep:
                        del self._cache[key]

    def count(self, *, exclude: set[str] | frozenset[str] = frozenset()) -> int:
        with self._lock:
            if not exclude:
                return len(self._cache)
            return sum(1 for key in self._cache if key not in exclude)

    def requestImage(self, image_id: str, size, requestedSize):  # type: ignore[override]
        parts = image_id.split("/", 1)
        kind = parts[0] if len(parts) > 1 else "cover"
        key = parts[1] if len(parts) > 1 else image_id

        with self._lock:
            cached = self._cache.get(key)
            if cached is not None and not cached.isNull():
                self._cache.move_to_end(key)
                img = cached.copy()
                if size is not None:
                    size.setWidth(img.width())
                    size.setHeight(img.height())
                return img

        if not key.strip() or "missing" in key.lower():
            return QImage()

        is_poster = kind == "poster"
        w = max(96, min(1280, requestedSize.width() if requestedSize.width() > 0 else (880 if is_poster else 320)))
        h = max(64, min(720, requestedSize.height() if requestedSize.height() > 0 else (495 if is_poster else 180)))

        img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(QColor("#0B1020"))
        digest = hashlib.sha256(key.encode("utf-8")).digest()
        accent = QColor(self._pick_accent(key, digest))

        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        grad = QLinearGradient(0, 0, w, h)
        grad.setColorAt(0.0, QColor("#0B1020"))
        grad.setColorAt(0.55, QColor(max(14, accent.red() // 4), max(16, accent.green() // 4), max(28, accent.blue() // 4)))
        grad.setColorAt(1.0, QColor("#11172A"))
        p.fillRect(0, 0, w, h, grad)

        bloom = QRadialGradient(w * 0.32, h * 0.36, max(w, h) * 0.56)
        c1 = QColor(accent)
        c1.setAlpha(110)
        bloom.setColorAt(0.0, c1)
        bloom.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(0, 0, w, h, bloom)

        p.setPen(QPen(QColor(255, 255, 255, 16), 1.0))
        step = max(32, w // 12)
        for gx in range(step, w, step):
            p.drawLine(gx, 0, gx, h)
        for gy in range(step, h, step):
            p.drawLine(0, gy, w, gy)

        ring = QRectF(w * 0.10, h * 0.16, min(w, h) * 0.52, min(w, h) * 0.52)
        p.setPen(QPen(QColor(255, 255, 255, 60), max(1.2, h / 220.0)))
        p.drawEllipse(ring)
        inner = ring.adjusted(ring.width() * 0.16, ring.height() * 0.16, -ring.width() * 0.16, -ring.height() * 0.16)
        p.setPen(QPen(QColor(accent.red(), accent.green(), accent.blue(), 170), max(1.5, h / 180.0)))
        p.drawEllipse(inner)

        wave = QPainterPath()
        pts = 28
        for i in range(pts + 1):
            t = i / pts
            px = w * (0.08 + 0.84 * t)
            py = h * 0.72 + ((digest[i % len(digest)] / 255.0) - 0.5) * h * 0.16 * max(0.25, 1.0 - abs(t - 0.5) * 1.4)
            wave.moveTo(QPointF(px, py)) if i == 0 else wave.lineTo(QPointF(px, py))
        p.setPen(QPen(QColor(255, 255, 255, 95), max(1.5, h / 210.0)))
        p.drawPath(wave)

        font = QFont(FONT_FAMILIES[0])
        font.setPixelSize(max(11, h // 24))
        font.setBold(True)
        p.setFont(font)
        p.setPen(QColor(245, 247, 250, 175))
        p.drawText(QRectF(w * 0.05, h * 0.84, w * 0.72, h * 0.11), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, "LINK MEDIA STAGE")
        p.end()

        if size is not None:
            size.setWidth(img.width())
            size.setHeight(img.height())
        return img

    @staticmethod
    def _pick_accent(key: str, digest: bytes) -> str:
        low = key.lower()
        for needle, role in (
            ("bili", "src-bilibili"),
            ("yt", "src-youtube"),
            ("youtube", "src-youtube"),
            ("quark", "src-quark"),
            ("baidu", "src-baidu"),
            ("123", "src-pan123"),
            ("mega", "src-mega"),
        ):
            if needle in low:
                return SOURCE_ACCENTS[role]
        vals = list(SOURCE_ACCENTS.values())
        return vals[digest[0] % len(vals)]
