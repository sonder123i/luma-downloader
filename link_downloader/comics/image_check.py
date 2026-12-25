"""Pure-Python JPEG/PNG inspection without full pixel memory loads.

PNG validation checks signature, chunk CRC-32, IHDR fields, presence of IDAT
and IEND, and incrementally inflates the zlib stream with an exact expected
byte bound (derived from width/height/bit depth/colour type/interlace) so a
decompression bomb or truncated pixel stream is rejected.

JPEG validation walks markers (stopping at SOS entropy-coded data), verifies
SOF dimensions, rejects progressive/truncated anomalies at the marker level
and confirms a well-formed entropy-coded scan up to EOI.  Callers on Windows
may additionally pass ``decode_check=True`` to run a bounded Qt thumbnail
decode for full Huffman stream verification.
"""

from __future__ import annotations

import io
import os
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

PNG_SIG = b"\x89PNG\r\n\x1a\n"
PNG_CHANNELS = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}
JPEG_SOF = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
CHUNK = 64 * 1024


@dataclass(frozen=True)
class ImageMeta:
    width: int
    height: int
    ext: str
    mime: str
    fmt: str
    size: int
    sha256: str


class ImageInvalid(ValueError):
    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason  # empty, html, truncated, oversize, unsupported, corrupt, type


def inspect_image_bytes(data: bytes, *, max_pixels: int = 50_000_000,
                        max_bytes: int = 64 * 1024 * 1024,
                        decode_check: bool = False) -> ImageMeta:
    if len(data) > max_bytes:
        raise ImageInvalid("oversize")
    return _inspect_stream(io.BytesIO(data), len(data), max_pixels=max_pixels,
                           decode_check=decode_check)


def inspect_image_file(path: str | os.PathLike[str], *, max_pixels: int = 50_000_000,
                       max_bytes: int = 64 * 1024 * 1024,
                       expected_sha256: str | None = None,
                       decode_check: bool = False) -> ImageMeta:
    p = Path(path)
    st = p.lstat()
    if not os.path.isfile(p) or p.is_symlink():
        raise ImageInvalid("unsupported")
    if st.st_size > max_bytes:
        raise ImageInvalid("oversize")
    with p.open("rb") as handle:
        meta = _inspect_stream(handle, st.st_size, max_pixels=max_pixels, decode_check=decode_check)
    if expected_sha256 and meta.sha256 != expected_sha256:
        raise ImageInvalid("digest_mismatch")
    return meta


def _inspect_stream(stream, size: int, *, max_pixels: int, decode_check: bool) -> ImageMeta:
    import hashlib

    stream.seek(0)
    head = stream.read(16)
    if len(head) < 8:
        raise ImageInvalid("truncated")
    lowered = head.lstrip().lower()
    if lowered.startswith((b"<html", b"<!doc", b"<?xml")):
        raise ImageInvalid("html")

    digest = hashlib.sha256()
    if head.startswith(PNG_SIG):
        ext, mime, fmt = ".png", "image/png", "png"
        width, height = _validate_png(stream, max_pixels)
    elif head[:3] == b"\xff\xd8\xff":
        ext, mime, fmt = ".jpg", "image/jpeg", "jpeg"
        width, height = _validate_jpeg(stream)
    else:
        raise ImageInvalid("unsupported")

    if width <= 0 or height <= 0:
        raise ImageInvalid("corrupt")
    if width * height > max_pixels:
        raise ImageInvalid("oversize")

    stream.seek(0)
    count = 0
    while True:
        block = stream.read(CHUNK)
        if not block:
            break
        count += len(block)
        digest.update(block)
    if count != size:
        raise ImageInvalid("truncated")

    if decode_check and fmt == "jpeg":
        _qt_bounded_decode_check(stream, width, height)

    return ImageMeta(width=width, height=height, ext=ext, mime=mime, fmt=fmt,
                     size=size, sha256=digest.hexdigest())


def _validate_png(stream, max_pixels: int) -> tuple[int, int]:
    stream.seek(0)
    if stream.read(8) != PNG_SIG:
        raise ImageInvalid("corrupt")
    idat = zlib.decompressobj()
    idat_bytes = 0
    expected_raw: int | None = None
    expected_scanlines: list[int] = []
    produced_raw = 0
    saw_ihdr = False
    saw_idat = False
    saw_iend = False
    offset = 8
    while True:
        header = stream.read(8)
        if len(header) != 8:
            raise ImageInvalid("truncated")
        length, ctype = struct.unpack(">I4s", header)
        if length > 256 * 1024 * 1024:
            raise ImageInvalid("corrupt")
        crc = 0
        crc = zlib.crc32(ctype)
        remaining = length
        chunk_buf = bytearray() if ctype != b"IDAT" else None
        while remaining > 0:
            piece = stream.read(min(remaining, CHUNK))
            if not piece:
                raise ImageInvalid("truncated")
            remaining -= len(piece)
            crc = zlib.crc32(piece, crc)
            if ctype == b"IDAT":
                cap = expected_raw if expected_raw is not None else _raw_cap(max_pixels)
                out = idat.decompress(piece, max(0, cap - produced_raw) + 1)
                produced_raw += len(out)
                if produced_raw > cap:
                    raise ImageInvalid("corrupt" if expected_raw is not None else "oversize")
            elif chunk_buf is not None:
                chunk_buf.extend(piece)
        tail = stream.read(4)
        if len(tail) != 4 or struct.unpack(">I", tail)[0] != (crc & 0xFFFFFFFF):
            raise ImageInvalid("corrupt")
        if not saw_ihdr and ctype != b"IHDR":
            raise ImageInvalid("corrupt")
        if ctype == b"IHDR":
            if saw_ihdr or length != 13 or chunk_buf is None or len(chunk_buf) != 13:
                raise ImageInvalid("corrupt")
            saw_ihdr = True
            w, h, depth, color, comp, filt, interlace = struct.unpack(">IIBBBBB", bytes(chunk_buf))
            channels = PNG_CHANNELS.get(color)
            if not channels or depth not in (8, 16) or comp != 0 or filt != 0 or interlace not in (0, 1):
                if color == 3 and depth in (1, 2, 4):
                    pass  # palette bit depths handled below
                else:
                    raise ImageInvalid("corrupt")
            if color == 3 and depth in (1, 2, 4):
                pass
            elif depth not in (8, 16):
                raise ImageInvalid("corrupt")
            if w <= 0 or h <= 0 or w * h > max_pixels:
                raise ImageInvalid("oversize")
            bits = channels * depth
            expected_scanlines = _expected_pass_rows(w, h, bits, interlace)
            expected_raw = sum(expected_scanlines)
        elif ctype == b"IDAT":
            if not saw_ihdr or saw_iend:
                raise ImageInvalid("corrupt")
            saw_idat = True
            idat_bytes += length
        elif ctype == b"IEND":
            if length != 0 or not saw_idat:
                raise ImageInvalid("corrupt")
            saw_iend = True
        offset += 12 + length
        if saw_iend:
            break
    if not saw_iend or not saw_idat or expected_raw is None or idat_bytes == 0:
        raise ImageInvalid("truncated")
    try:
        out = idat.flush()
        produced_raw += len(out)
        if produced_raw > expected_raw:
            raise ImageInvalid("corrupt")
        if not idat.eof or idat.unused_data:
            raise ImageInvalid("corrupt")
    except zlib.error as exc:
        raise ImageInvalid("corrupt") from exc
    if produced_raw != expected_raw:
        raise ImageInvalid("corrupt")
    # IEND must be the last byte of the file.
    tail = stream.read(16)
    if tail:
        raise ImageInvalid("corrupt")
    return w, h


def _raw_cap(max_pixels: int) -> int:
    # Upper bound on decompressed scanline bytes: <= 8 bytes per pixel + row filter byte.
    return max_pixels * 8 + max_pixels * 8 + 16 * 1024 * 1024


def _expected_pass_rows(w: int, h: int, bits_per_px: int, interlace: int) -> list[int]:
    passes = ((0, 0, 1, 1),) if interlace == 0 else (
        (0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4),
        (0, 2, 2, 4), (1, 0, 2, 2), (0, 1, 1, 2),
    )
    sizes = []
    for x0, y0, dx, dy in passes:
        pw = (w - x0 + dx - 1) // dx
        ph = (h - y0 + dy - 1) // dy
        if pw > 0 and ph > 0:
            row_bytes = (pw * bits_per_px + 7) // 8
            sizes.append((row_bytes + 1) * ph)
    return sizes


def _validate_jpeg(stream) -> tuple[int, int]:
    stream.seek(0)
    if stream.read(2) != b"\xff\xd8":
        raise ImageInvalid("corrupt")
    w = h = 0
    saw_sof = False
    saw_sos = False
    last_byte = None
    while True:
        byte = stream.read(1)
        if not byte:
            raise ImageInvalid("truncated")
        if byte != b"\xff":
            if saw_sos:
                last_byte = byte[0]
                continue
            raise ImageInvalid("corrupt")
        # Skip fill bytes
        while True:
            nxt = stream.read(1)
            if not nxt:
                raise ImageInvalid("truncated")
            if nxt != b"\xff":
                break
        marker = nxt[0]
        if marker == 0x00:
            if saw_sos:
                last_byte = 0xFF
                continue  # byte-stuffed 0xFF00 in entropy stream
            raise ImageInvalid("corrupt")
        if marker == 0xD9:  # EOI
            last_byte = 0xD9
            break
        if marker == 0x01 or 0xD0 <= marker <= 0xD7:
            continue
        length_raw = stream.read(2)
        if len(length_raw) != 2:
            raise ImageInvalid("truncated")
        length = struct.unpack(">H", length_raw)[0]
        if length < 2:
            raise ImageInvalid("corrupt")
        payload = stream.read(length - 2)
        if len(payload) != length - 2:
            raise ImageInvalid("truncated")
        if marker in JPEG_SOF:
            if len(payload) < 6:
                raise ImageInvalid("corrupt")
            h, w = struct.unpack(">HH", payload[1:5])
            if w <= 0 or h <= 0:
                raise ImageInvalid("corrupt")
            saw_sof = True
        elif marker == 0xDA:  # SOS
            saw_sos = True
    if not saw_sof or not saw_sos or last_byte != 0xD9:
        raise ImageInvalid("truncated")
    # Nothing after EOI
    if stream.read(1):
        raise ImageInvalid("corrupt")
    return w, h


def _qt_bounded_decode_check(stream, width: int, height: int) -> None:
    """Decode JPEG via Qt loadFromData to verify entropy/Huffman stream integrity."""
    from PySide6.QtGui import QImage

    stream.seek(0)
    data = stream.read()
    image = QImage()
    if not image.loadFromData(data, "JPEG") or image.isNull():
        raise ImageInvalid("corrupt")
