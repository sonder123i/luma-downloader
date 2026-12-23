"""Save one exact subtitle track declared by a single video.

The track is chosen in the UI from safe metadata returned by ``inspect``.  The
worker refreshes the video through the locked yt-dlp extractor with
``download=False`` and then matches the same language *and* the same source;
a missing or changed track is a failure, never a fallback to another one.

A subtitle format is either inline ``data`` (the locked Bilibili extractor
forms SRT text while building metadata) or one remote URL.  Remote bytes go
through the shared public transport in :mod:`link_downloader.web_media`:
validated public DNS/TLS, default HTTPS port, same-origin redirects, no Cookie
and no authorization header.  Nothing here requests a media/playlist format,
and no URL, signature or subtitle text is returned to the UI.
"""

from __future__ import annotations

import base64
import codecs
import os
import re
from pathlib import Path
from urllib.parse import unquote, urlsplit
from uuid import uuid4

from . import web_media

SUBTITLE_LIMIT = 4 * 1024 * 1024

NO_TRACK = "所选字幕已不可用，请重新解析链接后选择。"
INVALID_TRACK = "字幕轨道信息无效，请重新选择。"
INVALID_URL = "字幕地址无效或跳转异常，无法下载。"
STATUS_FAILED = "字幕服务器返回异常，无法下载。"
TYPE_FAILED = "字幕内容格式不支持，无法下载。"
TOO_LARGE = "字幕文件超过 4 MiB，无法下载。"
ENCODING_FAILED = "字幕内容编码无效，不是 UTF-8 文本，无法保存。"
EMPTY = "字幕文件为空或内容无效，无法下载。"
BAD_STRUCTURE = "字幕内容格式无效，不是有效的 SRT 或 WebVTT 文本。"
DOWNLOAD_FAILED = "字幕下载失败，请重试。"
SAVE_FAILED = "字幕保存失败，请检查保存目录和可用空间。"

KIND_LABELS = {"manual": "人工", "automatic": "自动"}
SKIP_LANGS = frozenset({"danmaku", "live_chat"})
_LANG = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}\Z")
_TIME = r"(?:\d{1,3}:)?\d{1,2}:\d{2}[,.]\d{1,3}"
_TIMECODE = re.compile(rf"\A{_TIME}\s*-->\s*{_TIME}(?:\s+.*)?\Z")
_INDEX = re.compile(r"\A\d+\Z")
_HTML_HINT = re.compile(r"<\s*(?:html|!doctype|body|script|head)\b", re.IGNORECASE)


def subtitle_tracks(info):
    """Return only safe ``{language, kind, title}`` metadata for the UI.

    Manual ``subtitles`` always precede automatic ``automatic_captions``, so a
    language offered by both appears twice with the human track first.  The
    extractor's format lists, URLs, signatures and cue text are never touched.
    """
    if not isinstance(info, dict):
        return []
    manual = info.get("subtitles")
    automatic = info.get("automatic_captions")
    result = []

    def usable(table):
        if not isinstance(table, dict):
            return []
        return [language for language in table
                if isinstance(language, str) and _LANG.fullmatch(language)
                and language.lower() not in SKIP_LANGS]

    languages = usable(manual)
    languages.extend(language for language in usable(automatic) if language not in languages)
    for language in languages:
        for kind, table in (("manual", manual), ("automatic", automatic)):
            if not isinstance(table, dict) or language not in table:
                continue
            # Offer only tracks with a savable SRT/WebVTT format that also has
            # a basic source (inline text or a requestable HTTPS address).
            if not _usable_candidates(table[language]):
                continue
            result.append({
                "language": language,
                "kind": kind,
                "title": f"{language}（{KIND_LABELS[kind]}）",
            })
    return result


def normalize_track(track):
    """Strictly validate a queued ``{language, kind}`` selection."""
    if not isinstance(track, dict) or set(track) != {"language", "kind"}:
        return None
    language, kind = track["language"], track["kind"]
    if kind not in KIND_LABELS:
        return None
    if (not isinstance(language, str) or not _LANG.fullmatch(language)
            or language.lower() in SKIP_LANGS):
        return None
    return {"language": language, "kind": kind}


def _formats(info, track):
    table = info.get("subtitles") if track["kind"] == "manual" else info.get("automatic_captions")
    formats = table.get(track["language"]) if isinstance(table, dict) else None
    return formats if isinstance(formats, (list, tuple)) else None


def _pick_formats(formats):
    """Return this track's SRT/WebVTT formats, SRT first, stable within ext."""
    candidates = []
    for entry in formats or ():
        if not isinstance(entry, dict):
            continue
        extension = str(entry.get("ext") or "").strip().lower().lstrip(".")
        if extension not in {"srt", "vtt"}:
            continue
        candidates.append((0 if extension == "srt" else 1, extension, entry))
    candidates.sort(key=lambda item: item[0])
    return [(extension, entry) for _rank, extension, entry in candidates]


def _format_usable(entry):
    """True when a format carries inline text or one requestable HTTPS URL."""
    data = entry.get("data")
    if isinstance(data, str):
        return True
    url = entry.get("url")
    return isinstance(url, str) and (url.lower().startswith("data:") or _https_url(url))


def _is_inline(entry):
    """True when a format's bytes come from metadata, not the network."""
    if isinstance(entry.get("data"), str):
        return True
    url = entry.get("url")
    return isinstance(url, str) and url.lower().startswith("data:")


def _usable_candidates(formats):
    """One shared filter for the UI list and the final choice: SRT first."""
    return [(extension, entry) for extension, entry in _pick_formats(formats)
            if _format_usable(entry)]


def _inline_data(entry):
    """Return inline SRT/WebVTT bytes, or ``None`` for a remote format."""
    data = entry.get("data")
    if isinstance(data, str):
        return data.encode("utf-8")
    url = entry.get("url")
    if not isinstance(url, str) or not url.lower().startswith("data:"):
        return None
    header, separator, payload = url.partition(",")
    if not separator:
        raise web_media.WebMediaError(INVALID_URL)
    try:
        if ";base64" in header.lower():
            return base64.b64decode(payload, validate=True)
        return unquote(payload).encode("utf-8")
    except (ValueError, UnicodeEncodeError) as error:
        raise web_media.WebMediaError(INVALID_URL) from error


def _https_url(url):
    """True for one site-declared address the subtitle transport may request."""
    if not isinstance(url, str) or not url.strip():
        return False
    try:
        parts = urlsplit(url.strip())
        host, port = parts.hostname, parts.port
    except ValueError:
        return False
    return (
        parts.scheme.lower() == "https"
        and bool(host)
        and port in (None, 443)
        and parts.username is None
        and parts.password is None
        and all(0x20 < ord(char) < 0x7F for char in (parts.path + parts.query))
    )


def _host_allowed(host):
    """The shared resolver/TLS boundary already enforces a public host."""
    return bool(host)


def _progress(progress, text, percent=None):
    if progress is not None:
        progress(text, percent)


def _fetch(url, progress=None):
    if not _https_url(url):
        raise web_media.WebMediaError(INVALID_URL)
    _final, response = web_media.open_public(
        url.strip(),
        allow_query=True,
        accept="text/plain,text/vtt,application/x-subrip,*/*",
        page=False,
        allowed=_host_allowed,
        message=INVALID_URL,
    )
    try:
        if response.status != 200:
            raise web_media.WebMediaError(STATUS_FAILED)
        encoding = response.headers.get("content-encoding", "identity").strip().lower()
        if encoding not in {"", "identity"}:
            raise web_media.WebMediaError(TYPE_FAILED)
        content_type = web_media.declared_type(response.headers.get("content-type", ""))
        family = content_type.split("/", 1)[0]
        if family in {"video", "audio", "image"} or content_type == "text/html":
            raise web_media.WebMediaError(TYPE_FAILED)
        length = response.content_length
        if length is not None and length > SUBTITLE_LIMIT:
            raise web_media.WebMediaError(TOO_LARGE)
        _progress(progress, "正在下载字幕…", 0)
        body = bytearray()
        total = 0
        for chunk in response.body_chunks(SUBTITLE_LIMIT):
            total += len(chunk)
            body.extend(chunk)
            if length:
                _progress(progress, "正在下载字幕…", min(99, int(total * 100 / length)))
        if not body:
            raise web_media.WebMediaError(EMPTY)
        if length is not None and total < length:
            raise web_media.WebMediaError(DOWNLOAD_FAILED)
        return bytes(body)
    except web_media.WebMediaError as error:
        if str(error) == web_media.PAGE_TOO_LARGE:
            raise web_media.WebMediaError(TOO_LARGE) from error
        if str(error) == web_media.PAGE_FAILED:
            raise web_media.WebMediaError(DOWNLOAD_FAILED) from error
        raise
    finally:
        response.close()


def _read_bytes(entry, progress=None):
    body = _inline_data(entry)
    if body is not None:
        if len(body) > SUBTITLE_LIMIT:
            raise web_media.WebMediaError(TOO_LARGE)
        _progress(progress, "正在保存字幕…")
        return body
    url = entry.get("url")
    return _fetch(url if isinstance(url, str) else None, progress)


def _decode(body):
    if body.startswith(codecs.BOM_UTF8):
        body = body[len(codecs.BOM_UTF8):]
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError as error:
        raise web_media.WebMediaError(ENCODING_FAILED) from error


def _blocks(text):
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    for block in re.split(r"\n{2,}", normalized):
        lines = [line.strip() for line in block.split("\n") if line.strip()]
        if lines:
            yield lines


def _valid_structure(text, extension):
    stripped = text.lstrip("\ufeff").strip()
    if not stripped:
        raise web_media.WebMediaError(EMPTY)
    if stripped.startswith("<") or _HTML_HINT.search(stripped[:512]):
        raise web_media.WebMediaError(TYPE_FAILED)
    header = stripped.upper().startswith("WEBVTT")
    for lines in _blocks(stripped):
        for index, line in enumerate(lines):
            if not _TIMECODE.fullmatch(line):
                continue
            if index + 1 >= len(lines) or _TIMECODE.fullmatch(lines[index + 1]):
                continue
            if extension == "srt":
                if index == 1 and _INDEX.fullmatch(lines[0]):
                    return True
                continue
            if header or "." in line:
                return True
    raise web_media.WebMediaError(BAD_STRUCTURE)


def _free_name(stage, filename):
    if not (stage / filename).exists():
        return filename
    stem, extension = os.path.splitext(filename)
    for number in range(2, 1000):
        candidate = f"{stem} ({number}){extension}"
        if not (stage / candidate).exists():
            return candidate
    raise web_media.WebMediaError(SAVE_FAILED)


def download_subtitle(info, track, stage, *, title="", progress=None):
    """Save exactly one selected track into ``stage`` and return its filename."""
    track = normalize_track(track)
    if track is None:
        raise web_media.WebMediaError(INVALID_TRACK)
    formats = _formats(info, track)
    candidates = _usable_candidates(formats)
    if not candidates:
        raise web_media.WebMediaError(NO_TRACK)
    last_error = None
    for extension, entry in candidates:
        inline = _is_inline(entry)
        try:
            body = _read_bytes(entry, progress)
            text = _decode(body)
            _valid_structure(text, extension)
        except web_media.WebMediaError as error:
            # Only inline bad content is free to skip: no request was made, so
            # a sibling format of this same track can still be chosen. Once a
            # remote URL has been requested there is no retry with another
            # address - this path fetches at most one remote subtitle URL.
            if inline and str(error) in {
                INVALID_URL, TOO_LARGE, EMPTY, TYPE_FAILED, ENCODING_FAILED, BAD_STRUCTURE,
            }:
                last_error = error
                continue
            raise
        break
    else:
        raise last_error or web_media.WebMediaError(NO_TRACK)
    stem = web_media.safe_stem(title if isinstance(title, str) else "", "字幕")
    language = web_media.safe_stem(track["language"], "language")
    filename = _free_name(
        Path(stage),
        f"{stem} · {language}（{KIND_LABELS[track['kind']]}）.{extension}",
    )
    part = Path(stage) / f".subtitle-{uuid4().hex}.part"
    try:
        # Only UTF-8 (optionally BOM) is accepted; save one exact, plain UTF-8
        # text. The extension comes from the selected format, never the bytes.
        part.write_bytes(text.encode("utf-8"))
        part.replace(Path(stage) / filename)
    except OSError as error:
        _discard(part)
        raise web_media.WebMediaError(SAVE_FAILED) from error
    except BaseException:
        _discard(part)
        raise
    return filename


def _discard(path):
    try:
        Path(path).unlink()
    except OSError:
        pass


def pick_preferred_tracks(info, mode="zh_orig"):
    """Select preferred subtitle languages using Simplified-first priority."""
    from . import subtitle_helpers
    return subtitle_helpers.pick_subtitles(info, mode=mode)


def fix_hls_vtt(playlist, fetch, *, offset=True):
    """Align timestamps across HLS ``#EXT-X-DISCONTINUITY`` VTT segments."""
    from . import subtitle_helpers
    return subtitle_helpers.parse_hls_discontinuity_vtt(playlist, fetch, offset=offset)
