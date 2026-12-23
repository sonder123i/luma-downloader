"""Deterministic procedural poster and cover QQuickImageProvider (no external network/files)."""

from __future__ import annotations

import hashlib
from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtQuick import QQuickImageProvider

from .theme_tokens import FONT_FAMILIES, SOURCE_ACCENTS


class MockImageProvider(QQuickImageProvider):
    """Generates clean, high-contrast procedural posters/covers keyed by opaque coverKey."""

    def __init__(self) -> None:
        super().__init__(QQuickImageProvider.ImageType.Image)

    def requestImage(self, image_id: str, size, requestedSize):  # type: ignore[override]
        # Expected: "cover/<coverKey>" or "poster/<coverKey>"
        parts = image_id.split("/", 1)
        kind = parts[0] if len(parts) > 1 else "cover"
        key = parts[1] if len(parts) > 1 else image_id

        if "fail" in key.lower() or "missing" in key.lower() or not key.strip():
            return QImage()

        is_poster = kind == "poster"
        default_w = 880 if is_poster else 320
        default_h = 495 if is_poster else 180
        req_w = requestedSize.width() if requestedSize.width() > 0 else default_w
        req_h = requestedSize.height() if requestedSize.height() > 0 else default_h
        w = max(96, min(1280, req_w))
        h = max(64, min(720, req_h))

        img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(QColor("#0B1020"))

        digest = hashlib.sha256(key.encode("utf-8")).digest()
        accent_hex = self._pick_accent(key, digest)
        accent = QColor(accent_hex)
        deep = QColor("#0B1020")
        mid = QColor(
            max(14, accent.red() // 4),
            max(16, accent.green() // 4),
            max(28, accent.blue() // 4),
        )

        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        bg_grad = QLinearGradient(0, 0, w, h)
        bg_grad.setColorAt(0.0, deep)
        bg_grad.setColorAt(0.55, mid)
        bg_grad.setColorAt(1.0, QColor("#11172A"))
        p.fillRect(0, 0, w, h, bg_grad)

        # Two soft optical blooms
        bloom1 = QRadialGradient(w * (0.28 + (digest[0] % 20) / 100.0), h * 0.35, max(w, h) * 0.58)
        c1 = QColor(accent)
        c1.setAlpha(115)
        bloom1.setColorAt(0.0, c1)
        bloom1.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(0, 0, w, h, bloom1)

        bloom2 = QRadialGradient(w * 0.78, h * 0.76, max(w, h) * 0.45)
        c2 = QColor(accent).lighter(125)
        c2.setAlpha(65)
        bloom2.setColorAt(0.0, c2)
        bloom2.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillRect(0, 0, w, h, bloom2)

        # Architectural editorial grid motif
        grid_pen = QPen(QColor(255, 255, 255, 16), 1.0)
        p.setPen(grid_pen)
        step = max(32, w // 12)
        for gx in range(step, w, step):
            p.drawLine(gx, 0, gx, h)
        for gy in range(step, h, step):
            p.drawLine(0, gy, w, gy)

        # Optical glass prism ring + signal wave motif
        ring_rect = QRectF(w * 0.10, h * 0.16, min(w, h) * 0.52, min(w, h) * 0.52)
        ring_pen = QPen(QColor(255, 255, 255, 60), max(1.2, h / 220.0))
        p.setPen(ring_pen)
        p.drawEllipse(ring_rect)

        inner_ring = ring_rect.adjusted(ring_rect.width() * 0.16, ring_rect.height() * 0.16,
                                        -ring_rect.width() * 0.16, -ring_rect.height() * 0.16)
        inner_pen = QPen(QColor(accent.red(), accent.green(), accent.blue(), 170), max(1.5, h / 180.0))
        p.setPen(inner_pen)
        p.drawEllipse(inner_ring)

        # Subtle stylized audio/data waveform arc across lower third
        wave_path = QPainterPath()
        pts = 28
        base_y = h * 0.72
        amp = h * 0.08
        for i in range(pts + 1):
            t = i / pts
            px = w * (0.08 + 0.84 * t)
            phase = ((digest[i % len(digest)] / 255.0) - 0.5) * 2.0
            envelope = 1.0 - abs(t - 0.5) * 1.4
            py = base_y + phase * amp * max(0.25, envelope)
            if i == 0:
                wave_path.moveTo(QPointF(px, py))
            else:
                wave_path.lineTo(QPointF(px, py))
        wave_pen = QPen(QColor(255, 255, 255, 95), max(1.5, h / 210.0))
        p.setPen(wave_pen)
        p.drawPath(wave_path)

        # Subtle frosted watermark pill at bottom-left (keeps bottom-right clear for duration badge)
        badge_font = QFont(FONT_FAMILIES[0])
        badge_font.setPixelSize(max(11, h // 24))
        badge_font.setBold(True)
        p.setFont(badge_font)
        p.setPen(QColor(245, 247, 250, 175))
        tag = self._label_for_key(key)
        p.drawText(QRectF(w * 0.05, h * 0.84, w * 0.72, h * 0.11), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, tag)

        p.end()
        if size is not None:
            size.setWidth(img.width())
            size.setHeight(img.height())
        return img

    def _pick_accent(self, key: str, digest: bytes) -> str:
        low = key.lower()
        if "bili" in low:
            return SOURCE_ACCENTS["src-bilibili"]
        if "yt" in low or "youtube" in low:
            return SOURCE_ACCENTS["src-youtube"]
        if "quark" in low:
            return SOURCE_ACCENTS["src-quark"]
        if "baidu" in low:
            return SOURCE_ACCENTS["src-baidu"]
        if "123" in low:
            return SOURCE_ACCENTS["src-pan123"]
        if "mega" in low:
            return SOURCE_ACCENTS["src-mega"]
        if "verified" in low:
            return "#34D399"
        keys = list(SOURCE_ACCENTS.values())
        return keys[digest[0] % len(keys)]

    def _label_for_key(self, key: str) -> str:
        low = key.lower()
        if "bili" in low:
            return "OPTICAL STAGE · BILIBILI SAMPLE"
        if "yt" in low:
            return "OPTICAL STAGE · PLAYLIST SAMPLE"
        if "verified" in low:
            return "VERIFIED ARTIFACT · 1080P"
        return "OPTICAL MEDIA STAGE · SYNTHETIC"
