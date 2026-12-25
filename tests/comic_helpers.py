"""Low-cost synthetic JPEG/PNG image and comic directory fixtures (no network)."""

from __future__ import annotations

import io
import os
import struct
import zlib
from pathlib import Path


def make_png_bytes(width: int, height: int, rgb: tuple[int, int, int] = (200, 30, 40)) -> bytes:
    def chunk(ctype: bytes, data: bytes) -> bytes:
        body = struct.pack(">I", len(data)) + ctype + data
        return body + struct.pack(">I", zlib.crc32(ctype + data) & 0xFFFFFFFF)

    row = b"\x00" + bytes(rgb) * width
    raw = row * height
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, level=6))
        + chunk(b"IEND", b"")
    )


def make_jpeg_bytes(width: int = 120, height: int = 180, color: tuple[int, int, int] = (240, 120, 30)) -> bytes:
    """Generate a real baseline JPEG via Qt (available in the project venv)."""
    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    from PySide6.QtGui import QColor, QImage, QPainter

    img = QImage(width, height, QImage.Format_RGB32)
    img.fill(QColor(*color))
    painter = QPainter(img)
    painter.setBrush(QColor((color[0] + 90) % 255, (color[1] + 40) % 255, (color[2] + 120) % 255))
    painter.drawRect(width // 6, height // 6, max(1, width // 2), max(1, height // 2))
    painter.end()
    arr = QByteArray()
    buf = QBuffer(arr)
    buf.open(QIODevice.WriteOnly)
    ok = img.save(buf, "JPEG", 85)
    buf.close()
    if not ok:
        raise RuntimeError("QImage JPEG encoder unavailable")
    return bytes(arr)


def write_fixture_comic(root: Path, *, layout: str = "single") -> Path:
    root.mkdir(parents=True, exist_ok=True)
    if layout == "single":
        names = ["cover.png", "1.png", "2.png", "10.png", "第2页a.png", "第10页b.png"]
        # Use deterministic filenames where natural sort order is checked explicitly
        names = ["page2.png", "page10.png", "page1.png", "封面.png", "p-02a.png", "p-1a.png"]
        for i, name in enumerate(names):
            (root / name).write_bytes(make_jpeg_bytes(100 + i, 150) if i % 2 else make_png_bytes(110 + i, 170))
    elif layout == "multi":
        for ch_dir, count in [("第10话", 4), ("第2话", 5), ("番外2", 2), ("第1话", 3)]:
            sub = root / ch_dir
            sub.mkdir(exist_ok=True)
            for p in range(1, count + 1):
                (sub / f"{p:02d}.jpg").write_bytes(make_jpeg_bytes(90 + p, 140 + p))
    return root
