"""Regenerate Luma's theme marks and multi-resolution Windows icon with Qt."""
from pathlib import Path
from struct import pack

from PySide6.QtCore import QBuffer, QIODevice, QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ASSETS = Path(__file__).resolve().parents[1] / "link_downloader" / "assets"
SIZES = (16, 20, 24, 32, 40, 48, 64, 96, 128, 256)


def mark(ink, mono=False):
    dot = ink if mono else "url(#orb)"
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="120" height="120" viewBox="0 0 120 120">
  <defs>
    <radialGradient id="orb" cx="23%" cy="14%" r="95%">
      <stop stop-color="#79f5e0" offset="0"/>
      <stop stop-color="#2cccef" offset=".34"/>
      <stop stop-color="#4171ff" offset=".74"/>
      <stop stop-color="#895aff" offset="1"/>
    </radialGradient>
  </defs>
  <path fill="{ink}" d="M16 25a14 14 0 0 1 28 0v32c0 16 8 24 24 24h24a14 14 0 0 1 0 28H66C34 109 16 90 16 59Z"/>
  <circle cx="82" cy="37" r="18" fill="{dot}"/>
</svg>
"""


def tile(renderer, size):
    # The neutral tile keeps the stem legible on both light and dark taskbars.
    image = QImage(size * 4, size * 4, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(image.width() / 120, image.height() / 120)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#fafafa"))
    painter.drawRoundedRect(QRectF(1, 1, 118, 118), 29, 29)
    inset = 4 if size <= 24 else 9
    renderer.render(painter, QRectF(inset, inset, 120 - 2 * inset, 120 - 2 * inset))
    painter.end()
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.scaledToWidth(size, Qt.TransformationMode.SmoothTransformation).save(buf, "PNG"):
        raise RuntimeError("PNG encoder unavailable")
    return bytes(buf.data())


def main():
    ASSETS.mkdir(exist_ok=True)
    for theme, ink in (("day", "#151515"), ("night", "#fafafa"), ("contrast", "#ffffff")):
        (ASSETS / f"luma-{theme}.svg").write_text(
            mark(ink, theme == "contrast"), encoding="utf-8", newline="\n"
        )
    renderer = QSvgRenderer(str(ASSETS / "luma-day.svg"))
    if not renderer.isValid():
        raise RuntimeError("Invalid Luma SVG")
    directory = bytearray(pack("<HHH", 0, 1, len(SIZES)))
    images = bytearray()
    for size in SIZES:
        data = tile(renderer, size)
        offset = 6 + 16 * len(SIZES) + len(images)
        directory.extend(pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset))
        images.extend(data)
    (ASSETS / "luma.ico").write_bytes(directory + images)


if __name__ == "__main__":
    main()
