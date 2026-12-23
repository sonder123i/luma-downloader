"""Workbench input-boundary helpers (parity127 B3).

Pure helpers for drag-and-drop / multi-file import and the explicit
"识别网页媒体" (ordinary web page scan) entry.  They mirror the classic
``LinkPage.accept_drop`` / ``LinkPage.web_page`` rules while keeping all
privacy, confirmation and duplicate constraints of the workbench:

* only local absolute paths are read; file URLs are never decoded here;
* text and QR images reuse :mod:`link_downloader.import_links` (bounded size,
  bounded images, no logging of passwords);
* ``.torrent`` files are validated with :mod:`link_downloader.torrent_input`
  (v1 only, private torrents are refused before any engine request);
* the ordinary-page scan never claims dedicated share / gallery / collection
  links, which stay on their own readers.

Independent implementation written for Luma after a read-only comparison with
upstream v2.9.2 (``app/gui.py`` drop handlers, ``app/results_page.py``
``_qr_from_files`` / ``_import_links`` / ``_submit_torrent_files``,
``app/qr_import.py``); no upstream code is copied here.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

from .. import (
    bilibili_collection,
    bilibili_favorites,
    bilibili_space,
    domestic_short_links,
    douyin_gallery,
    import_links,
    instagram_gallery,
    kuaishou_gallery,
    torrent_input,
    web_media,
    x_gallery,
    xiaohongshu_gallery,
    youtube_playlist,
)

# Classic wording for the ordinary-page scan when a link belongs to a
# dedicated reader (link_page.py add_result(web=True)).
_SHORT_REASON = "是短视频分享链接"
_DOUYIN_REASON = "是抖音图文"
_KUAISHOU_REASON = "是快手图文"
_X_REASON = "是 X 帖子"
_INSTAGRAM_REASON = "是 Instagram 帖子"
_XHS_REASON = "是小红书笔记"
_DEDICATED_REASON = "是专用集合页面"
_BAD_URL_REASON = "不是可识别的公开网页地址"

_TORRENT_ERRORS = {torrent_input.INVALID, torrent_input.V2, torrent_input.PRIVATE}


def web_page_problem(url: str) -> str:
    """Why the ordinary-page scan must not read ``url`` (``""`` = eligible).

    Mirrors the classic exclusions one for one: short share links and the
    dedicated gallery / playlist / collection / space readers keep their own
    path; every other HTTP(S) page (including plain video pages and WeChat
    Channels pages) may be scanned explicitly.
    """
    text = str(url or "").strip()
    if not text:
        return _BAD_URL_REASON
    try:
        if domestic_short_links.short_ref(text) is not None:
            return _SHORT_REASON
        if douyin_gallery.gallery_ref(text) is not None:
            return _DOUYIN_REASON
        if kuaishou_gallery.gallery_ref(text) is not None:
            return _KUAISHOU_REASON
        if x_gallery.gallery_ref(text) is not None:
            return _X_REASON
        if instagram_gallery.gallery_ref(text) is not None:
            return _INSTAGRAM_REASON
        if xiaohongshu_gallery.gallery_ref(text) is not None:
            return _XHS_REASON
        if youtube_playlist.playlist_ref(text) is not None:
            return _DEDICATED_REASON
        if bilibili_favorites.favorites_ref(text) is not None:
            return _DEDICATED_REASON
        if bilibili_collection.collection_ref(text) is not None:
            return _DEDICATED_REASON
        if bilibili_space.space_ref(text) is not None:
            return _DEDICATED_REASON
    except ValueError:
        return _BAD_URL_REASON
    if web_media.channels_page(text):
        return ""
    from urllib.parse import urlsplit
    try:
        parts = urlsplit(text)
        scheme_ok = parts.scheme.lower() in {"http", "https"} and bool(parts.hostname)
    except ValueError:
        scheme_ok = False
    return "" if scheme_ok else _BAD_URL_REASON


def _local_path(raw: Any) -> tuple[str, str]:
    """Return ``(path, problem)`` for one dropped/selected item.

    Only plain local absolute paths are accepted.  URLs (including
    ``file:`` URLs), UNC paths and relative names are refused so nothing
    outside the user's explicit local file can be read.
    """
    text = str(raw or "").strip()
    if not text:
        return "", ""
    if len(text) >= 2 and text[0] == text[-1] == '"':
        text = text[1:-1].strip()
    lower = text.lower()
    if lower.startswith("file:") or "://" in text:
        return "", "拖入项必须是本地文件，链接地址不会被当作文件读取。"
    if text.startswith("\\\\") or text.startswith("//"):
        return "", "不支持网络共享路径，请复制到本机后再导入。"
    path = Path(text)
    if not path.is_absolute():
        return "", f"只接受本地绝对路径：{path.name or text}"
    return str(path), ""


def _torrent_error(error: BaseException) -> str:
    detail = str(error)
    if detail in _TORRENT_ERRORS:
        return detail
    return "种子文件无法读取或无效，已跳过。"


def handle_drop(paths: Iterable[Any] | None, text: str = "") -> dict[str, Any]:
    """Classify dropped/imported paths and plain text.

    Returns ``{"text", "notes", "errors", "torrents"}``:

    * ``text`` merges readable text files, QR images and dropped plain text in
      input order (bounded by :mod:`link_downloader.import_links`);
    * ``notes`` lists what was imported (file names / "拖入的文本");
    * ``errors`` lists per-item reasons (names only, never file contents);
    * ``torrents`` holds validated local v1 ``.torrent`` absolute paths.
    """
    local: list[str] = []
    torrents: list[str] = []
    errors: list[str] = []
    for raw in paths or ():
        path, problem = _local_path(raw)
        if problem:
            errors.append(problem)
            continue
        if not path:
            continue
        if path.lower().endswith(".torrent"):
            target = Path(path)
            try:
                if not target.is_file():
                    raise ValueError(torrent_input.INVALID)
                torrent_input._read_metadata(target)
            except (ValueError, OSError) as error:
                errors.append(f"{target.name} · {_torrent_error(error)}")
                continue
            torrents.append(path)
            continue
        local.append(path)
    plain = str(text or "")
    merged, notes, more_errors = import_links.collect_dropped(local, plain)
    errors.extend(more_errors)
    return {"text": merged, "notes": notes, "errors": errors, "torrents": torrents}


def summarize_import(result: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    """Build a short (message, toasts) summary for an import result.

    Messages contain only counts and file names; no link, password or hash
    ever appears in them.
    """
    toasts: list[dict[str, Any]] = []
    notes = list(result.get("notes") or [])
    errors = list(result.get("errors") or [])
    torrents = list(result.get("torrents") or [])
    body = bool(str(result.get("text") or "").strip())
    if body and notes:
        toasts.append({"text": "已导入 " + "、".join(notes) + "。", "level": "info"})
    elif body:
        toasts.append({"text": "已导入拖入的内容。", "level": "info"})
    if torrents:
        first = Path(torrents[0]).name
        text_note = f"已打开种子文件 {first}，确认后才会连接其他节点。"
        if len(torrents) > 1:
            text_note = f"一次只打开一个种子文件，已打开 {first}；其余 {len(torrents) - 1} 个未处理。"
        toasts.append({"text": text_note, "level": "info"})
    if errors:
        toasts.append({"text": "；".join(errors), "level": "warning"})
    if not body and not torrents and not errors:
        toasts.append({"text": "没有可导入的文本、图片或种子文件。", "level": "warning"})
    return "；".join(t["text"] for t in toasts), toasts
