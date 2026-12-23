"""Windows-safe filename sanitization and collision-free path reservation.

Handles extended Windows reserved device names (including ``CONIN$``,
``CONOUT$``, and superscript ``COM¹/²/³`` / ``LPT¹/²/³``) and length-prefixed
path-component encoding so ``["a/b"]`` never collides with ``["a", "b"]``.
"""

from __future__ import annotations

import re
from typing import Sequence

_INVALID_CHARS = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_BASE_RESERVED = frozenset(
    {
        "CON", "PRN", "AUX", "NUL",
        "CONIN$", "CONOUT$",
        "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
        "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
        "COM¹", "COM²", "COM³",
        "LPT¹", "LPT²", "LPT³",
    }
)


def encode_path_components(parts: Sequence[str]) -> str:
    """Length-prefix raw path segments so ``['a/b']`` != ``['a', 'b']``."""
    return "".join(f"{len(str(p))}:{p}" for p in parts)


def sanitize_windows_name(raw: str, fallback: str = "file") -> str:
    """Return a Windows-safe single filename component."""
    cleaned = _INVALID_CHARS.sub("_", str(raw or "")).strip().rstrip(". ")
    if not cleaned:
        cleaned = fallback
    stem = cleaned.split(".", 1)[0].rstrip(" ").upper()
    if stem in _BASE_RESERVED:
        cleaned = "_" + cleaned
    return cleaned


def is_same_windows_file(st_dev_a: int, st_ino_a: int, st_dev_b: int, st_ino_b: int, *, windows: bool = True) -> bool:
    """Compare file identities safely across 32-bit Windows volume serial vs 64-bit st_dev."""
    if not st_ino_a or not st_ino_b:
        return False
    dev_a = (st_dev_a & 0xFFFFFFFF) if windows else st_dev_a
    dev_b = (st_dev_b & 0xFFFFFFFF) if windows else st_dev_b
    return dev_a == dev_b and st_ino_a == st_ino_b
