"""Read link text from dropped files and clipboard content.

Nothing here touches the network or the download engine: the helpers only turn
text into lines, drop duplicates and keep the result bounded so a huge file
cannot freeze the window.
"""

from __future__ import annotations

from pathlib import Path

from .link_input import LinkCandidate, parse_links

MAX_FILE_BYTES = 512 * 1024
MAX_LINES = 200
TEXT_SUFFIXES = {".txt", ".text", ".md", ".list", ".csv"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
MAX_IMAGE_PIXELS = 24_000_000
MAX_IMAGES = 4


def read_qr_links(image):
    """Decode locally. Only return link text for review, never open a QR target."""
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage, QPixmap
    import zxingcpp

    if not isinstance(image, (QImage, QPixmap)) or image.isNull():
        return "", "图片无法读取。"
    if image.width() * image.height() > MAX_IMAGE_PIXELS:
        return "", "图片过大，请裁剪二维码后重试。"
    if isinstance(image, QPixmap):
        image = image.toImage()
    if max(image.width(), image.height()) > 2048:
        image = image.scaled(2048, 2048, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    gray = image.convertToFormat(QImage.Format_Grayscale8)
    try:
        codes = zxingcpp.read_barcodes(gray, formats=zxingcpp.BarcodeFormat.QRCode,
                                       text_mode=zxingcpp.TextMode.Plain)
    except (ValueError, TypeError, RuntimeError):
        return "", "二维码识别失败，请换一张清晰的图片。"
    links = {}
    for code in codes:
        value = code.text.strip()
        if (not value.lower().startswith(("https://", "http://")) or
                any(c.isspace() or not c.isprintable() for c in value)):
            continue
        items = parse_links(value)
        if len(items) == 1 and isinstance(items[0], LinkCandidate):
            # Preserve extraction codes and MEGA fragments until normal parsing.
            links[value] = None
    if not links:
        return "", "未识别到含网页链接的二维码，请裁剪后重试。"
    return "\n".join(links), ""


def read_qr_file(path):
    from PySide6.QtGui import QImageReader

    try:
        if path.stat().st_size > 16 * 1024 * 1024:
            return "", "图片超过 16 MB，请裁剪后重试。"
    except OSError:
        return "", "图片无法读取。"
    fmt = path.suffix[1:].lower().replace("jpg", "jpeg")
    reader = QImageReader(str(path), fmt.encode("ascii"))
    reader.setAutoDetectImageFormat(False)
    size = reader.size()
    if not size.isValid() or size.isEmpty():
        return "", "图片无法读取。"
    if size.width() * size.height() > MAX_IMAGE_PIXELS:
        return "", "图片过大，请裁剪二维码后重试。"
    return read_qr_links(reader.read())


def decode_text(raw: bytes) -> str:
    """Decode a text file, tolerating UTF-8 BOM and common Chinese encodings."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            pass
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def read_text_file(path) -> tuple[str, str]:
    """Return (text, error). Only small plain-text files are accepted."""
    target = Path(path)
    try:
        if target.stat().st_size > MAX_FILE_BYTES:
            return "", f"文件超过 {MAX_FILE_BYTES // 1024} KB，已跳过：{target.name}"
        raw = target.read_bytes()
    except OSError as error:
        return "", f"无法读取 {target.name}：{error.strerror or error}"
    return decode_text(raw), ""


def link_lines(text: str) -> list[str]:
    """Keep one copy of each recognised link, in the order they appear."""
    seen = set()
    lines = []
    for candidate in parse_links(text or ""):
        url = getattr(candidate, "url", "")
        if not url or url in seen:
            continue
        seen.add(url)
        lines.append(url)
        if len(lines) >= MAX_LINES:
            break
    return lines


def collect_dropped(paths, text: str = "") -> tuple[str, list[str], list[str]]:
    """Build the text to append from dropped files and a plain-text drop.

    Returns (merged_text, notes, errors): notes describe what was imported and
    errors list files that could not be read.
    """
    chunks = []
    notes = []
    errors = []
    if text.strip():
        chunks.append(text.strip())
        notes.append("拖入的文本")
    images = 0
    for path in paths or ():
        target = Path(path)
        suffix = target.suffix.lower()
        if suffix in IMAGE_SUFFIXES:
            images += 1
            if images > MAX_IMAGES:
                if images == MAX_IMAGES + 1:
                    errors.append(f"一次最多识别 {MAX_IMAGES} 张图片，多余图片已跳过。")
                continue
            content, error = read_qr_file(target)
            if error:
                errors.append(f"{target.name} · {error}")
                continue
        elif suffix in TEXT_SUFFIXES:
            content, error = read_text_file(target)
        else:
            errors.append(f"只接受文本或二维码图片：{target.name}")
            continue
        if error:
            errors.append(error)
            continue
        if not content.strip():
            errors.append(f"{target.name} 没有内容")
            continue
        chunks.append(content.strip())
        notes.append(target.name)
    return "\n".join(chunks), notes, errors
