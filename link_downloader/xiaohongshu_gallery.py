"""Read one public Xiaohongshu image note and download only selected media.

The note page is read through the shared public transport in :mod:`web_media`;
the embedded ``window.__INITIAL_STATE__`` value is parsed as data (plain JSON,
with the locked ``js_to_json`` transformer only as a fallback) and no page
script is ever executed.  A reply is used only when its ``noteDetailMap``
contains the requested 24-hex id and every explicitly declared note id agrees.

Every item the note itself declares is offered in its original order: one entry
per image, a declared live-photo video directly after that image.  A video note
is not a gallery and is never offered with its cover image.  Only the media the
user picks is requested; the queue address is the canonical note address plus a
``#media=`` selector made of the kind, the original position and a digest of a
stable file id (or the resource authority and path, never the temporary query).
A refreshed signature therefore keeps the same selector while a swapped or
moved resource is refused.

Share parameters (``xsec_token`` / ``xsec_source``) are accepted only as an
explicit, bounded, in-memory context for the matching note page request.  They
are never written into a result, a resource address, a queue record, a history
row or a file name.  The module has no Qt dependency.
"""

from __future__ import annotations

import hashlib
import json
import posixpath
import re
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit, urlunsplit

from . import web_media

PAGE_DOMAINS = frozenset({"xiaohongshu.com", "www.xiaohongshu.com"})
MEDIA_DOMAINS = ("xhscdn.com",)
MEDIA_HOSTS_EXACT = frozenset({"ci.xiaohongshu.com"})
MAX_ITEMS = 50
MEDIA_KINDS = ("image", "live")
KIND_LABELS = {"image": "图片", "live": "实况"}
KIND_PROGRESS = {"image": "图片", "live": "实况视频"}
KIND_FAMILIES = {"image": "image/", "live": "video/"}
KIND_EXTENSIONS = {"image": ".jpg", "live": ".mp4"}
MIME_EXTENSIONS = {
    "avif": ".avif", "gif": ".gif", "heic": ".heic", "jpeg": ".jpg",
    "jpg": ".jpg", "png": ".png", "webp": ".webp",
    "mp4": ".mp4", "mov": ".mov", "webm": ".webm", "mpeg": ".mp4",
    "quicktime": ".mov", "x-m4v": ".m4v",
}
HTML_TYPES = ("text/html", "application/xhtml+xml")

INVALID_URL = "小红书图文仅支持 xiaohongshu.com 的公开笔记链接。"
INVALID_SELECTION = "媒体选择无效。"
PAGE_ACCESS = "该小红书笔记访问受限，无法识别。"
PAGE_FAILED = "无法读取小红书笔记，请检查网络后重试。"
NO_DATA = "小红书笔记没有返回内容，可能已删除或设为私密。"
LOGIN_REQUIRED = "该小红书笔记需要登录后才能查看。"
CONTEXT_REQUIRED = "该笔记需要分享参数，请重新粘贴完整链接后重试。"
VIDEO_WITH_CONTEXT = "需要分享参数的视频笔记，本轮图文入口不处理，请使用原有视频流程。"
NOT_GALLERY = "这个作品不是图文，无法识别。"
NO_IMAGES = "图文笔记中没有找到可下载的图片。"
ID_MISMATCH = "笔记信息与链接不一致，请重新识别。"
TOO_MANY = "笔记媒体超过 50 项，无法识别。"
SELECTION_CHANGED = "选中的媒体已不存在或已变化，请重新识别笔记。"
CONTEXT_MISMATCH = "分享参数与队列中的笔记不一致，已拒绝下载。"
INVALID_CONTEXT = "分享参数无效，请重新粘贴完整链接。"
RESOURCE_BLOCKED = "该媒体地址不允许下载。"
MEDIA_FAILED = "媒体下载失败，请重试。"
MEDIA_TYPE = "该地址不是可下载的图片或视频。"
MEDIA_TOO_LARGE = "媒体文件超过 256 MiB，无法下载。"
MEDIA_EMPTY = "媒体文件为空，无法下载。"

_NOTE_PATH = re.compile(r"/(?:explore|discovery/item)/([0-9a-f]{24})\Z")
_SELECTION = re.compile(r"(image|live)\.(?:0|[1-9][0-9]{0,3})\.([0-9a-f]{16})\Z")
_INITIAL_STATE = re.compile(r"window\.__INITIAL_STATE__\s*=\s*")
_HOST_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z")
_CONTEXT_KEYS = ("xsec_token", "xsec_source")
_TOKEN_VALUE = re.compile(r"[A-Za-z0-9_.~=-]{1,200}\Z")
_SOURCE_VALUE = re.compile(r"[A-Za-z0-9_.~-]{1,64}\Z")
_MAX_CONTEXT_PAIRS = 32
_MAX_CONTEXT_QUERY = 1024
_FRAGMENT = "media="
MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Mobile/15E148 Safari/604.1"
)


from .platform_errors import PlatformError
class GalleryError(PlatformError):
    """A fixed, displayable message that never echoes the source response."""


class NotGalleryVideo(Exception):
    """The trusted, same-id note is an ordinary video, not a gallery.

    The worker turns this into ``media_type='video'`` so the entry page runs
    its existing single-video inspection exactly once on the original address.
    """

    def __init__(self, note=None):
        super().__init__()
        self.note = note


@dataclass(frozen=True)
class PostRef:
    """One recognised image note: its id and canonical public address."""

    post_id: str
    canonical_url: str


def gallery_ref(url):
    """Return the note reference for ``url``, or ``None`` for other links.

    Only HTTPS on the default port, without user information or a malformed
    port, may pass; the path must be ``/explore/<24 hex>`` or
    ``/discovery/item/<24 hex>`` on an exact Xiaohongshu host.  Shared-text
    queries and a fragment are not part of the identity: the canonical address
    is always ``https://www.xiaohongshu.com/explore/<id>``.  Short links,
    rednote, lookalike hosts and every other address keep their old routing.
    """
    if not isinstance(url, str):
        return None
    text = url.strip()
    try:
        parts = urlsplit(text)
        host = parts.hostname
        port = parts.port
    except (ValueError, UnicodeError):
        return None
    if parts.scheme.lower() != "https" or not host:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if parts.netloc.rsplit("@", 1)[-1].endswith(":"):
        # An explicit empty port is malformed even though urlsplit reports None.
        return None
    if port is not None and port != 443:
        return None
    host = host.lower()
    if host not in PAGE_DOMAINS:
        return None
    match = _NOTE_PATH.fullmatch(parts.path)
    if match is None:
        return None
    note_id = match.group(1)
    return PostRef(note_id, f"https://www.xiaohongshu.com/explore/{note_id}")


def share_context(url):
    """Return a bounded note-page URL carrying only explicit share parameters.

    ``xsec_token`` and ``xsec_source`` are the only accepted keys; their values
    are used verbatim inside strict length and character bounds.  Unknown keys,
    a fragment and any other host or path are dropped.  A repeated accepted
    key, an over-long value or an oversized query is refused as a whole instead
    of forwarding duplicate items.  ``None`` means there is no usable share
    context, which is the normal case for a public note.
    """
    ref = gallery_ref(url)
    if ref is None or not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url.strip())
        raw_query = parts.query
        pairs = parse_qsl(raw_query, keep_blank_values=False)
    except (ValueError, UnicodeError):
        return None
    if len(raw_query) > _MAX_CONTEXT_QUERY or len(pairs) > _MAX_CONTEXT_PAIRS:
        return None
    kept = {}
    for key, value in pairs:
        if key not in _CONTEXT_KEYS:
            continue
        if key in kept:
            # A repeated share key is ambiguous: refuse it as a whole.
            return None
        pattern = _TOKEN_VALUE if key == "xsec_token" else _SOURCE_VALUE
        if pattern.fullmatch(value) is None:
            # An over-long or malformed value is skipped, never forwarded.
            continue
        kept[key] = value
    if not kept:
        return None
    query = "&".join(f"{key}={kept[key]}" for key in _CONTEXT_KEYS if key in kept)
    return f"{ref.canonical_url}?{query}"


def selection_url(post_url, selection):
    """Return the canonical note address plus the internal ``#media=`` choice."""
    ref = gallery_ref(post_url)
    if ref is None:
        raise GalleryError(INVALID_URL)
    if not is_selection(selection):
        raise GalleryError(INVALID_SELECTION)
    return f"{ref.canonical_url}#{_FRAGMENT}{selection}"


def is_selection(value):
    """True for a well-formed, URL-free media selection."""
    return isinstance(value, str) and _SELECTION.fullmatch(value) is not None


def inspect_gallery(post_url, context_url=None, *, preview_video=False):
    """Read one public image note and return ``(title, entries)``.

    ``entries`` follows the note order: each image once, a declared live-photo
    video directly after its image.  Each entry carries a continuous index, a
    display title, its ``media_kind`` and a URL-free ``selection``.  A trusted
    same-id ordinary video raises :class:`NotGalleryVideo` instead; a video
    that needs share parameters is refused except during scoped preview, when
    the worker can select a declared source without persisting parameters.
    """
    ref = gallery_ref(post_url)
    if ref is None:
        raise GalleryError(INVALID_URL)
    context = _require_context(context_url, ref.post_id)
    try:
        title, items = _read_gallery(ref, context)
    except NotGalleryVideo:
        if context is not None and not preview_video:
            raise GalleryError(VIDEO_WITH_CONTEXT) from None
        raise
    return title, [
        {
            "index": item["index"],
            "title": item["title"],
            "media_kind": item["kind"],
            "selection": item["selection"],
        }
        for item in items
    ]


def download_media(internal_url, stage, progress=None, context_url=None, *, pacer=None):
    """Download the one media item named by an internal ``#media=`` address.

    The note is read again and its identity verified, so a stale selection
    fails instead of fetching a different resource.  Any share context must
    belong to the same note and is used for that note's page request only.
    """
    ref, selection = _selection_request(internal_url)
    context = _require_context(context_url, ref.post_id)
    try:
        _title, items = _read_gallery(ref, context)
    except NotGalleryVideo as error:
        raise GalleryError(SELECTION_CHANGED) from error
    item = next((entry for entry in items if entry["selection"] == selection), None)
    if item is None:
        raise GalleryError(SELECTION_CHANGED)
    return _download(item, Path(stage), progress, **({"pacer": pacer} if pacer is not None else {}))


# ---------------------------------------------------------------------------
# Reading the note
# ---------------------------------------------------------------------------


def _require_context(context_url, post_id):
    if context_url is None:
        return None
    ref = gallery_ref(context_url)
    if ref is None or ref.post_id != post_id:
        raise GalleryError(CONTEXT_MISMATCH)
    context = share_context(context_url)
    if context is None:
        raise GalleryError(INVALID_CONTEXT)
    return context


def _read_gallery(ref, context=None):
    try:
        text = _note_page(ref, context)
        note = _post_note(text, ref.post_id, context=context)
    except GalleryError as error:
        # Desktop anonymous requests to Xiaohongshu often 302 to /login even when
        # the shared link still renders publicly on the mobile discovery page.
        if str(error) not in {LOGIN_REQUIRED, NO_DATA}:
            raise
        try:
            text = _note_page(ref, context, discovery=True, mobile=True)
            note = _post_note(text, ref.post_id, context=context)
        except GalleryError:
            raise error from None
    if note.get("type") == "video":
        raise NotGalleryVideo(note)
    title = web_media.clean_title(note.get("title") or note.get("desc")) or \
        f"小红书图文 {ref.post_id}"
    return title, _media_items(note)


def _note_page(ref, context=None, *, discovery=False, mobile=False):
    """Fetch the note page through the shared public transport."""
    url = context or ref.canonical_url
    if discovery:
        parts = urlsplit(url)
        url = urlunsplit(("https", parts.netloc or "www.xiaohongshu.com",
                          f"/discovery/item/{ref.post_id}", parts.query, ""))
    extra = {"user_agent": MOBILE_UA} if mobile else {}
    try:
        _final, response = web_media.open_public(
            url,
            allow_query=context is not None,
            accept="text/html,application/xhtml+xml",
            page=True,
            allowed=_page_host,
            message=PAGE_FAILED,
            **extra,
        )
    except web_media.WebMediaError as error:
        raise GalleryError(PAGE_FAILED) from error
    try:
        web_media.check_request_limit(response)
        if response.status in {401, 403}:
            raise GalleryError(CONTEXT_REQUIRED if context is None else PAGE_ACCESS)
        if response.status != 200:
            raise GalleryError(PAGE_FAILED)
        content_type = response.headers.get("content-type", "")
        if web_media.declared_type(content_type) not in HTML_TYPES:
            raise GalleryError(PAGE_FAILED)
        encoding = response.headers.get("content-encoding", "identity")
        if encoding.strip().lower() not in {"", "identity"}:
            raise GalleryError(PAGE_FAILED)
        body = web_media.read_body(response, web_media.HTML_LIMIT)
    finally:
        response.close()
    return web_media.decode_body(body, content_type)


def _post_note(text, note_id, *, context=None):
    """Parse ``__INITIAL_STATE__`` and return only the requested note object."""
    match = _INITIAL_STATE.search(text)
    if match is None:
        raise _missing_error(text, context=context)
    data = _state_object(text[match.end():])
    if not isinstance(data, dict):
        raise _missing_error(text, context=context)
    try:
        detail = data["note"]["noteDetailMap"][note_id]
        note = detail["note"] if isinstance(detail, dict) else None
    except (KeyError, TypeError):
        note = None
    if not isinstance(note, dict):
        # Mobile /discovery/item pages place the note under noteData.data.noteData.
        try:
            mobile_note = data["noteData"]["data"]["noteData"]
            note = mobile_note if isinstance(mobile_note, dict) else None
        except (KeyError, TypeError):
            note = None
    if not isinstance(note, dict):
        raise _missing_error(text, context=context)
    for key in ("noteId", "id"):
        declared = note.get(key)
        if declared is not None and str(declared) != note_id:
            raise GalleryError(ID_MISMATCH)
    return note


def _state_object(raw):
    """Decode one JSON object; fall back to the locked JS-to-JSON transformer."""
    try:
        value, _end = json.JSONDecoder().raw_decode(raw)
        return value
    except ValueError:
        pass
    end = _object_end(raw)
    if end is None:
        raise GalleryError(NO_DATA)
    snippet = raw[:end]
    try:
        value, _parsed = json.JSONDecoder().raw_decode(snippet)
        return value
    except ValueError:
        pass
    try:
        from yt_dlp.utils import js_to_json
        return json.loads(js_to_json(snippet))
    except (ValueError, TypeError, ImportError):
        raise GalleryError(NO_DATA) from None


def _object_end(text):
    """Find the end of the first balanced ``{...}`` outside quoted strings."""
    start = text.find("{")
    if start < 0:
        return None
    depth = 0
    quoted = False
    escaped = False
    for index in range(start, len(text)):
        char = text[index]
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
            continue
        if char == '"':
            quoted = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index + 1
    return None


def _missing_error(text, *, context=None):
    lowered = text.lower()
    if any(hint in lowered for hint in ("登录", "login", "sign in")):
        return GalleryError(LOGIN_REQUIRED)
    if context is None and any(
        hint in lowered for hint in ("xsec_token", "xsec_source", "分享参数", "share")
    ):
        return GalleryError(CONTEXT_REQUIRED)
    return GalleryError(NO_DATA)


def _media_items(note):
    """Build the ordered item list: each image, then its live photo."""
    images = note.get("imageList")
    if not isinstance(images, list) or not images:
        raise GalleryError(NO_IMAGES)
    items = []
    found = 0
    for ordinal, image in enumerate(images, start=1):
        if not isinstance(image, dict):
            continue
        target = _image_target(image)
        if target is None:
            continue
        found += 1
        items.append(_entry("image", ordinal, f"图片 {ordinal}", target))
        live = _live_target(image)
        if live is not None:
            items.append(_entry("live", ordinal, f"实况 {ordinal}", live))
        if len(items) > MAX_ITEMS:
            raise GalleryError(TOO_MANY)
    if not found:
        raise GalleryError(NO_IMAGES)
    for index, entry in enumerate(items, start=1):
        entry["index"] = index
    return items


def _entry(kind, position, title, target):
    url, digest = target
    return {
        "kind": kind,
        "index": 0,
        "title": title,
        "selection": f"{kind}.{position}.{digest}",
        "url": url,
    }


def _image_target(image):
    """Pick one declared image address; alternate formats are one item."""
    identity = _identity(image.get("fileId"))
    candidates = []
    for key in ("urlOriginal", "urlOrigin"):
        target = _resource(image.get(key), identity)
        if target:
            return target
    info = image.get("infoList")
    if isinstance(info, list):
        for variant in info:
            if isinstance(variant, dict) and variant.get("imageScene") in ("ORIGINAL", "WB_ORIGINAL"):
                target = _resource(variant.get("url"), identity)
                if target:
                    return target
    for key in ("urlDefault", "url"):
        value = image.get(key)
        if isinstance(value, str):
            candidates.append(value)
    info = image.get("infoList")
    if isinstance(info, list):
        for item in info:
            if isinstance(item, dict) and isinstance(item.get("url"), str):
                candidates.append(item["url"])
    for url in candidates:
        target = _resource(url, identity)
        if target is not None:
            return target
    return None


def _live_target(image):
    """Return the live-photo video declared by a marked image, if any."""
    if not image.get("livePhoto"):
        return None
    stream = image.get("stream")
    if not isinstance(stream, dict):
        return None
    for codec in ("h264", "h265"):
        entries = stream.get(codec)
        if not isinstance(entries, list):
            continue
        for item in entries:
            if not isinstance(item, dict):
                continue
            candidates = []
            if isinstance(item.get("masterUrl"), str):
                candidates.append(item["masterUrl"])
            backups = item.get("backupUrls")
            if isinstance(backups, list):
                candidates.extend(value for value in backups if isinstance(value, str))
            for url in candidates:
                target = _resource(url)
                if target is not None:
                    return target
    return None


def _identity(value):
    """Return a stable, bounded object identity when the note declares one."""
    if not isinstance(value, str) or not value or len(value) > 512:
        return None
    for char in value:
        if unicodedata.category(char) in {"Cc", "Cf", "Cs", "Co", "Cn"}:
            return None
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return value


def _resource(url, identity=None):
    """Validate one declared resource address; return ``(url, digest)``.

    Only HTTPS on the default port on a real ``xhscdn.com`` subdomain or the
    exact ``ci.xiaohongshu.com`` host is accepted, with no user information or
    malformed port.  The site's own address and signature are kept verbatim.
    The digest covers the declared file id, or else the authority and path;
    the temporary query is excluded so a refreshed signature still matches.
    """
    if not isinstance(url, str):
        return None
    text = url.strip()
    if not text or any(char in text for char in "\r\n\t "):
        return None
    try:
        parts = urlsplit(text)
        host = parts.hostname
        port = parts.port
    except (ValueError, UnicodeError):
        return None
    scheme = parts.scheme.lower()
    if scheme not in {"https", "http"} or not host:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if parts.netloc.rsplit("@", 1)[-1].endswith(":"):
        return None
    if port is not None and port != (443 if scheme == "https" else 80):
        return None
    host = host.lower()
    if not _resource_host(host):
        return None
    # Xiaohongshu's page state often publishes verified xhscdn URLs as http://.
    # Upgrade strictly to HTTPS on the default port while keeping the path/query.
    scheme = "https"
    path = parts.path or "/"
    query = parts.query
    target = f"{path}?{query}" if query else path
    if not all(0x20 < ord(char) < 0x7F for char in target):
        return None
    authority = f"[{host}]" if ":" in host else host
    normalized = urlunsplit((scheme, authority, path, query, ""))
    digest = _digest(identity or f"{authority}{path}")
    if digest is None:
        return None
    return normalized, digest


def _digest(value):
    try:
        encoded = value.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return hashlib.sha256(encoded).hexdigest()[:16]


def _selection_request(url):
    ref = gallery_ref(url)
    if ref is None:
        raise GalleryError(INVALID_URL)
    fragment = urlsplit(url).fragment
    if not fragment.startswith(_FRAGMENT):
        raise GalleryError(INVALID_SELECTION)
    selection = fragment[len(_FRAGMENT):]
    if not is_selection(selection):
        raise GalleryError(INVALID_SELECTION)
    return ref, selection


def _page_host(host):
    return host in PAGE_DOMAINS


def _resource_host(host):
    if host in MEDIA_HOSTS_EXACT:
        return True
    if not host.endswith(".xhscdn.com") or host.endswith("..xhscdn.com"):
        return False
    return all(_HOST_LABEL.fullmatch(label) for label in host.split("."))


# ---------------------------------------------------------------------------
# Downloading one selected resource
# ---------------------------------------------------------------------------


def _download(item, stage, progress, pacer=None):
    kind = item["kind"]
    family = KIND_FAMILIES[kind]
    label = f"正在下载{KIND_PROGRESS[kind]}…"
    try:
        _final, response = web_media.open_public(
            item["url"],
            allow_query=True,
            accept=f"{family}*",
            page=False,
            allowed=_resource_host,
            message=RESOURCE_BLOCKED,
        )
    except web_media.WebMediaError as error:
        raise GalleryError(MEDIA_FAILED) from error

    last = [0.0]

    def report(percent):
        if progress is None:
            return
        now = time.monotonic()
        if now - last[0] < web_media.PROGRESS_INTERVAL:
            return
        last[0] = now
        progress(label, percent)

    total = 0
    part = None
    try:
        try:
            if response.status != 200:
                raise GalleryError(MEDIA_FAILED)
            encoding = response.headers.get("content-encoding", "identity")
            if encoding.strip().lower() not in {"", "identity"}:
                raise GalleryError(MEDIA_FAILED)
            content_type = response.headers.get("content-type", "")
            if not web_media.declared_type(content_type).startswith(family):
                raise GalleryError(MEDIA_TYPE)
            length = response.content_length
            needs_check = length is None or response.chunked
            if length is not None and length > web_media.MEDIA_LIMIT:
                raise GalleryError(MEDIA_TOO_LARGE)
            filename = _filename(item, content_type)
            part = stage / f".{filename}.part"
            if progress is not None:
                progress(label, 0)
            with open(part, "xb") as handle:
                for chunk in response.body_chunks(web_media.MEDIA_LIMIT):
                    if pacer is not None:
                        pacer.consume(len(chunk))
                    total += len(chunk)
                    handle.write(chunk)
                    if length:
                        report(min(99, int(total * 100 / length)))
        finally:
            response.close()
        if total <= 0:
            raise GalleryError(MEDIA_EMPTY)
        if length is not None and total != length:
            raise GalleryError(MEDIA_FAILED)
        if needs_check:
            try:
                web_media.verify_media_integrity(part, filename)
            except web_media.WebMediaError as error:
                raise GalleryError(str(error)) from error
        with open(part, "rb") as handle:
            real_ext = web_media.sniff_ext(handle.read(16))
        if real_ext:
            cur_ext = Path(filename).suffix.lower()
            if cur_ext == ".jpeg":
                cur_ext = ".jpg"
            if real_ext != cur_ext:
                filename = f"{Path(filename).stem}{real_ext}"
        part.replace(stage / filename)
    except web_media.WebMediaError as error:
        _discard(part)
        if str(error) == web_media.PAGE_TOO_LARGE:
            raise GalleryError(MEDIA_TOO_LARGE) from error
        raise GalleryError(MEDIA_FAILED) from error
    except OSError:
        _discard(part)
        raise GalleryError(MEDIA_FAILED)
    except BaseException:
        _discard(part)
        raise
    return filename


def _filename(item, content_type):
    """Build one safe, kind-marked file name for the staging directory."""
    kind = item["kind"]
    position = int(item["selection"].split(".")[1])
    subtype = web_media.declared_type(content_type).split("/", 1)[-1]
    extension = MIME_EXTENSIONS.get(subtype, "") or KIND_EXTENSIONS[kind]
    return f"小红书图文 {KIND_LABELS[kind]}{position}{extension}"


def _discard(path):
    if path is None:
        return
    try:
        Path(path).unlink()
    except OSError:
        pass
