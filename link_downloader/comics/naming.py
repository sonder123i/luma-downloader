"""Natural sorting and safe, deterministic file naming for comic books."""

from __future__ import annotations

import os
import re
import unicodedata
from pathlib import Path

_SPLIT = re.compile(r"(\d+)")
_BAD_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f\ud800-\udfff\u202a-\u202e\u2066-\u2069]')
_DEVICE = re.compile(
    r"^(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³])(?:\s|\..*)*$",
    re.IGNORECASE,
)


def natural_key(text: str):
    """Case-insensitive natural sort key with deterministic tie-break.

    ``第2话`` sorts before ``第10话``; ``1.jpg`` and ``01.jpg`` stay adjacent
    with ``01`` before ``1`` deterministically.
    """
    parts = _SPLIT.split(str(text))
    key = []
    for part in parts:
        if part.isdigit():
            key.append((0, int(part), len(part), ""))
        else:
            key.append((1, part.casefold(), part, 0))
    return key


def chapter_sort_key(rel_parts) -> tuple:
    """Sort chapter paths component by component naturally."""
    return tuple(natural_key(part) for part in rel_parts)


def clean_stem(value: str, *, max_codepoints: int = 100, fallback: str = "未命名") -> str:
    text = unicodedata.normalize("NFC", str(value or ""))
    text = _BAD_CHARS.sub("_", text).strip().rstrip(" .")
    text = text or fallback
    if _DEVICE.match(text):
        text = "_" + text
    if len(text) > max_codepoints:
        text = text[:max_codepoints].rstrip(" .") or fallback
    # Windows MAX_PATH budget check is applied in fit_stem_for_dir.
    return text


def fit_stem_for_dir(stem: str, directory: str | os.PathLike[str]) -> str:
    budget = min(110, 235 - len(str(Path(directory).absolute()).encode("utf-16-le")) // 2)
    if budget < 8:
        raise ValueError("保存目录路径过长，请选择较短的目录。")
    raw = clean_stem(stem).encode("utf-16-le")[: 2 * budget]
    return clean_stem(raw.decode("utf-16-le", "ignore"))


def unique_filename(directory: Path, stem: str, ext: str, *, conflict: str = "rename",
                    existing_names: set[str] | None = None) -> str | None:
    """Return a non-existing filename inside ``directory`` (never overwrites).

    Pure helper: callers still use atomic exclusive creation on write.
    ``existing_names`` lets confirmation previews match actual reservation.
    """
    if ext not in {".cbz", ".epub", ".zip"}:
        raise ValueError("unsupported book extension")
    stem = fit_stem_for_dir(stem, directory)
    names = {n.casefold() for n in existing_names} if existing_names is not None else set()
    for n in range(10000):
        candidate = f"{stem}{f' ({n})' if n else ''}{ext}"
        if existing_names is not None:
            if candidate.casefold() in names:
                if conflict == "skip":
                    return None
                continue
        target = directory / candidate
        if conflict == "skip" and os.path.lexists(target):
            return None
        if not os.path.lexists(target):
            return candidate
        if conflict == "skip":
            return None
    raise OSError("同名文件过多，请更换保存目录。")
