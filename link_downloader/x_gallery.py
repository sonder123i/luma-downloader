"""Read one public X/Twitter post and download only the selected media.

The status is read through the locked yt-dlp TwitterIE's existing public
``_extract_status`` access path (guest access, no cookie jar, no browser
profile and no anti-bot extension); this module never runs a page script and
never touches the browser's saved session.  Only the returned status whose own
``id_str``/``id`` matches the requested post is used, so a retweet that
yt-dlp unwraps to another post is refused instead of being treated as the
requested one.

Only ``extended_entities.media`` of that original post is considered: quoted
posts, retweets and third-party cards are never expanded.  A post with photos
becomes a gallery in media order; a declared ``video``/``animated_gif`` is
offered through its official ``video_info.variants`` direct MP4 with the
highest declared bitrate.  HLS-only or untrusted media is counted as
unavailable instead of being silently left out.

Everything on the wire for the selected file goes through :mod:`web_media`:
the same resolver and public-address rule, DNS/TLS setup, body limits, status
and media-type checks and the same "same origin only" redirect rule.  Only the
exact ``pbs.twimg.com`` image host and ``video.twimg.com`` video host may be
opened.  The per-item resource address stays inside this worker process and is
never put into a result entry, a queue record or a history row.  A queue
address is the canonical post address plus a ``#media=`` selection that names
the kind, the original media position and a digest of the stable media
identity (the media id, or the authority plus path when no id is declared).

The module has no Qt dependency.
"""

from __future__ import annotations

import hashlib
import posixpath
import re
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from . import web_media, x_animation

PAGE_DOMAINS = frozenset({
    "x.com",
    "www.x.com",
    "twitter.com",
    "www.twitter.com",
    "mobile.twitter.com",
})
IMAGE_HOST = "pbs.twimg.com"
VIDEO_HOST = "video.twimg.com"
MAX_ITEMS = 50
MEDIA_KINDS = ("image", "video")
KIND_LABELS = {"image": "图片", "video": "视频"}
KIND_PROGRESS = {"image": "图片", "video": "视频"}
KIND_FAMILIES = {"image": "image/", "video": "video/"}
KIND_EXTENSIONS = {"image": ".jpg", "video": ".mp4"}
MIME_EXTENSIONS = {
    "avif": ".avif", "gif": ".gif", "heic": ".heic", "jpeg": ".jpg",
    "jpg": ".jpg", "m4a": ".m4a", "mov": ".mov", "mp3": ".mp3",
    "mp4": ".mp4", "mpeg": ".mp3", "oga": ".oga", "ogg": ".ogg",
    "opus": ".opus", "png": ".png", "wav": ".wav", "webm": ".webm",
    "webp": ".webp",
}

INVALID_URL = "X 图文仅支持 x.com 或 twitter.com 的公开帖子链接。"
PAGE_FAILED = "无法读取 X 帖子，请检查网络后重试。"
PAGE_ACCESS = "该 X 帖子访问受限，无法识别。"
LOGIN_REQUIRED = "该 X 帖子要求登录或受保护，无法读取。"
RATE_LIMITED = "该 X 帖子暂时受限，请稍后重试。"
NO_DATA = "X 帖子没有返回内容，可能已删除或设为私密。"
ID_MISMATCH = "帖子信息与链接不一致，请重新识别。"
NOT_GALLERY = "这个帖子不是图文，无法识别。"
NO_MEDIA = "原帖中没有找到可下载的图片或视频。"
TOO_MANY = "帖子媒体超过 50 项，无法识别。"
SELECTION_CHANGED = "选中的媒体已不存在或已变化，请重新识别帖子。"
INVALID_SELECTION = "媒体选择无效。"
RESOURCE_BLOCKED = "该媒体地址不允许下载。"
MEDIA_FAILED = "媒体下载失败，请重试。"
MEDIA_TYPE = "该地址不是可下载的图片或视频。"
MEDIA_TOO_LARGE = "媒体文件超过 256 MiB，无法下载。"
MEDIA_EMPTY = "媒体文件为空，无法下载。"

# ``/<user>/status/<id>`` on a known host, or the canonical ``/i/web/status``
# form.  The id is ASCII digits only; a ``/video/N`` or ``/photo/N`` suffix,
# a short link, a profile or any other path keeps its existing routing.
_STATUS_PATH = re.compile(r"/([A-Za-z0-9_]{1,30})/status/([0-9]{1,25})/?\Z")
_WEB_STATUS_PATH = re.compile(r"/i/web/status/([0-9]{1,25})/?\Z")
_SELECTION = re.compile(r"(image|video)\.(?:0|[1-9][0-9]{0,3})\.([0-9a-f]{16})\Z")
_FRAGMENT = "media="
_TCO = re.compile(r"\s*https?://t\.co/\S+")
_CARD_MEDIA_KEYS = frozenset({
    "player_stream_url",
    "player_url",
    "amplify_url_vmap",
    "unified_card",
})
_CARD_MEDIA_NAMES = ("player", "broadcast", "unified_card", "amplify", "appplayer", "video")
# The locked extractor's syndication fallback returns this shape; its
# ``extended_entities.media`` mixes the original post's media with the quoted
# post's media, so the original post's own ``mediaDetails`` is the only
# trusted list there.
_SYNDICATION_KEYS = ("mediaDetails", "quoted_tweet")


from .platform_errors import PlatformError
class GalleryError(PlatformError):
    """A fixed, displayable message that never echoes the source response."""


class NotGalleryVideo(Exception):
    """A trusted, same-id post has video evidence but no original-post photo.

    This is a signal to the worker, not a displayable error: the worker turns
    it into a ``media_type='video'`` result frame so the entry page can fall
    back to its existing single-video inspection exactly once.
    """


class Inspection(tuple):
    """``(title, entries)`` plus how many visible media could not be offered.

    Iterating or unpacking returns the two documented values; the extra
    ``unavailable`` attribute only feeds the worker's optional reply field and
    never turns the result into a third tuple element.
    """

    def __new__(cls, title, entries, unavailable=0):
        result = super().__new__(cls, (title, entries))
        result.unavailable = unavailable
        return result


class _QuietLogger:
    """Keep raw extractor output and signed URLs out of the UI protocol."""

    def debug(self, message):
        pass

    warning = error = debug


@dataclass(frozen=True)
class PostRef:
    """One recognised post: its id and canonical public address."""

    post_id: str
    canonical_url: str


@dataclass(frozen=True)
class MediaRef:
    post: PostRef
    kind: str
    position: int


def indexed_ref(url):
    """An explicit original-post media position, distinct from a whole gallery."""
    if not isinstance(url, str) or any(ch in url for ch in "\r\n\t"):
        return None
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    match = re.fullmatch(r"(.+[^/])/(photo|video)/([0-9]{1,5})/?", parts.path)
    if not match:
        return None
    ref = gallery_ref(parts._replace(path=match[1], query="", fragment="").geturl())
    if not ref:
        return None
    return MediaRef(ref, "image" if match[2] == "photo" else "video", int(match[3]))


def gallery_ref(url):
    """Return the post reference for ``url``, or ``None`` for other links.

    Only HTTPS on the default port (or an explicit 443), without user
    information or a malformed port, may pass; the path must be
    ``/<ascii user>/status/<digits>`` or ``/i/web/status/<digits>`` on one of
    the known X/Twitter hosts.  One trailing slash may be present; a query or
    fragment is dropped by normalization.  ``/video/N``/``/photo/N``, short
    links, profiles, look-alike hosts and every other site keep their existing
    routing because this function rejects them.
    """
    if not isinstance(url, str):
        return None
    text = url.strip()
    try:
        parts = urlsplit(text)
        host = parts.hostname
        port = parts.port
    except ValueError:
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
    if host not in PAGE_DOMAINS or not host.isascii():
        return None
    post_id = _post_id(parts.path)
    if post_id is None:
        return None
    return PostRef(post_id, f"https://x.com/i/web/status/{post_id}")


def _post_id(path):
    match = _WEB_STATUS_PATH.fullmatch(path)
    if match is not None:
        return match.group(1)
    match = _STATUS_PATH.fullmatch(path)
    if match is None:
        return None
    if match.group(1).lower() == "i":
        # ``/i/status/<id>`` is not the accepted ``/i/web/status`` form.
        return None
    return match.group(2)


def selection_url(post_url, selection):
    """Return the canonical post address plus the internal ``#media=`` choice."""
    ref = gallery_ref(post_url)
    if ref is None:
        raise GalleryError(INVALID_URL)
    if not is_selection(selection):
        raise GalleryError(INVALID_SELECTION)
    return f"{ref.canonical_url}#{_FRAGMENT}{selection}"


def is_selection(value):
    """True for a well-formed, URL-free media selection."""
    return isinstance(value, str) and _SELECTION.fullmatch(value) is not None


def inspect_gallery(post_url):
    """Read one public post and return ``(title, entries)``.

    ``entries`` follows the original media order: every photo once and every
    declared direct MP4 video once.  Each entry carries a continuous
    ``index``, a display ``title``, its ``media_kind`` and the ``selection``
    string; no resource address is included.  A visible item that cannot be
    offered (HLS-only video, foreign host, unusable photo) is counted in the
    returned object's ``unavailable`` attribute (see :class:`Inspection`).

    An animation-only post with a trusted MP4 also offers format selection.
    Ordinary video-only posts retain the single-video fallback.
    """
    requested = indexed_ref(post_url)
    ref = requested.post if requested else gallery_ref(post_url)
    if ref is None:
        raise GalleryError(INVALID_URL)
    if requested and not 1 <= requested.position <= MAX_ITEMS:
        raise GalleryError("媒体序号超出范围，请检查分享链接。")
    status = _status(ref.post_id)
    title, items, unavailable = _read(status, ref.post_id, indexed=bool(requested))
    if requested:
        # Positions refer to the unfiltered media array, including unavailable entries.
        items = [item for item in items if item["kind"] == requested.kind
                 and item["selection"].split(".")[1] == str(requested.position)]
        if not items:
            raise GalleryError("指定位置的媒体不可用或类型不符，请核对原帖链接。")
        items[0]["index"] = requested.position
        unavailable = 0
    entries = [
        {
            "index": item["index"],
            "title": item["title"],
            "media_kind": item["kind"],
            "selection": item["selection"],
            **({"animated": True} if item.get("animated") else {}),
        }
        for item in items
    ]
    return Inspection(title, entries, unavailable)


def download_media(internal_url, stage, progress=None, *, pacer=None):
    """Download the one media item named by an internal ``#media=`` address.

    The post is read again and its identity is verified, so a stale selection
    fails instead of fetching a different resource.  Only that one resource is
    requested; the staging file is published by the existing download job.
    """
    ref, selection = _selection_request(internal_url)
    as_gif = selection.endswith(".gif")
    selection = selection.removesuffix(".gif")
    try:
        title, items, _unavailable = _read(_status(ref.post_id), ref.post_id, indexed=True)
    except NotGalleryVideo as error:
        raise GalleryError(SELECTION_CHANGED) from error
    item = next(
        (entry for entry in items if entry["selection"] == selection), None
    )
    if item is None or (as_gif and not item.get("animated")):
        raise GalleryError(SELECTION_CHANGED)
    filename = _download(item, title, Path(stage), progress, **({"pacer": pacer} if pacer is not None else {}))
    if not as_gif:
        return filename
    source = Path(stage) / filename
    try:
        return x_animation.convert(source, progress)
    except x_animation.ConversionError as error:
        raise GalleryError(str(error)) from error
    finally:
        _discard(source)


# ---------------------------------------------------------------------------
# Reading the post through the locked extractor
# ---------------------------------------------------------------------------


def _fetch_status(post_id):
    """Return the raw status through the locked yt-dlp TwitterIE.

    This is the single seam for independent offline tests: production keeps
    it unchanged, while a test may replace this module attribute with a
    function that returns one status object for a post id.
    """
    from yt_dlp import YoutubeDL
    from yt_dlp.extractor.twitter import TwitterIE

    options = {
        "quiet": True,
        "noprogress": True,
        "cachedir": False,
        "socket_timeout": 12,
        "logger": _QuietLogger(),
    }
    with YoutubeDL(options) as engine:
        return TwitterIE(engine)._extract_status(post_id)


def _status(post_id):
    """Fetch and strictly validate the original post's own identity."""
    try:
        status = _fetch_status(post_id)
    except GalleryError:
        raise
    except Exception as error:
        raise GalleryError(_fetch_error(error)) from error
    if not isinstance(status, dict) or not status:
        raise GalleryError(NO_DATA)
    _check_id(status, post_id)
    return status


def _fetch_error(error):
    """Map an extractor failure to one fixed message without echoing it."""
    text = str(error).lower()
    if "rate-limit" in text or "rate limit" in text or "429" in text or "too many requests" in text:
        return RATE_LIMITED
    if any(
        hint in text
        for hint in ("protect", "not authorized", "login", "authentication", "nsfw", "sign in")
    ):
        return LOGIN_REQUIRED
    if any(
        hint in text
        for hint in ("not found", "404", "410", "unavailable", "tombstone", "deleted", "no longer available")
    ):
        return NO_DATA
    return PAGE_FAILED


def _check_id(status, post_id):
    """Reject a status whose own ids are missing, contradictory or different."""
    values = []
    for key in ("id_str", "id"):
        value = status.get(key)
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (str, int)):
            raise GalleryError(ID_MISMATCH)
        text = str(value)
        if not text.isdigit() or len(text) > 25:
            raise GalleryError(ID_MISMATCH)
        values.append(text)
    if not values:
        raise GalleryError(ID_MISMATCH)
    if len(set(values)) > 1:
        raise GalleryError(ID_MISMATCH)
    if values[0] != post_id:
        raise GalleryError(ID_MISMATCH)


def _read(status, post_id, *, posters=False, indexed=False):
    """Build the ordered entry list from the original post's media only."""
    title = _title(status, post_id)
    media = _media(status)
    if len(media) > MAX_ITEMS:
        raise GalleryError(TOO_MANY)
    photos = [
        item for item in media
        if isinstance(item, dict) and item.get("type") == "photo"
    ]
    animations_only = media and all(
        isinstance(row, dict) and row.get("type") == "animated_gif" and _video_target(row)
        for row in media)
    if not indexed and not photos and not animations_only:
        if _has_video_media(media) or _card_video(status):
            # Video evidence without an original-post photo: let the worker
            # fall back to the existing single-video inspection exactly once.
            raise NotGalleryVideo
        raise GalleryError(NO_MEDIA)
    items = []
    unavailable = 0
    image_number = 0
    video_number = 0
    for position, item in enumerate(media, start=1):
        if not isinstance(item, dict):
            unavailable += 1
            continue
        kind = item.get("type")
        if kind == "photo":
            image_number += 1
            target = _image_target(item)
            if target is None:
                unavailable += 1
                continue
            items.append(
                _entry("image", position, image_number, f"图片 {image_number}", target)
            )
        elif kind in {"video", "animated_gif"}:
            video_number += 1
            target = _video_target(item)
            if target is None:
                # HLS-only or untrusted video: explicitly counted, never
                # silently omitted from a supposedly complete gallery.
                unavailable += 1
                continue
            items.append(
                _entry("video", position, video_number, f"视频 {video_number}", target)
            )
            if kind == "animated_gif":
                items[-1].update(animated=True, title=f"动图 {video_number}")
            if posters and (poster := _image_target(item)):
                items[-1]["poster"] = poster[0]
        else:
            unavailable += 1
    if not items:
        raise GalleryError(NO_MEDIA)
    if len(items) > MAX_ITEMS:
        raise GalleryError(TOO_MANY)
    for index, entry in enumerate(items, start=1):
        entry["index"] = index
    return title, items, unavailable


def _media(status):
    """Return the original post's own media list, nothing else.

    The syndication fallback of the locked extractor builds
    ``extended_entities.media`` from the original post *and* from the quoted
    post, so that list may contain a quoted post's media.  In that shape only
    the original post's own ``mediaDetails`` is trusted; a quoted post's
    ``mediaDetails`` is never expanded and never listed.
    """
    if any(key in status for key in _SYNDICATION_KEYS):
        details = status.get("mediaDetails")
        if not isinstance(details, list):
            return []
        return details
    entities = status.get("extended_entities")
    if not isinstance(entities, dict):
        return []
    media = entities.get("media")
    return media if isinstance(media, list) else []


def _has_video_media(media):
    """True for a declared ordinary video/animated gif in the media list."""
    return any(
        isinstance(item, dict) and item.get("type") in {"video", "animated_gif"}
        for item in media
    )


def _card_video(status):
    """True only when the original post's card declares playable media."""
    card = status.get("card")
    if not isinstance(card, dict):
        return False
    values = card.get("binding_values")
    if isinstance(values, dict) and _CARD_MEDIA_KEYS.intersection(
        str(key) for key in values
    ):
        return True
    name = str(card.get("name") or "").lower()
    return any(token in name for token in _CARD_MEDIA_NAMES)


def _title(status, post_id):
    text = status.get("full_text")
    if not isinstance(text, str):
        text = status.get("text")
    if isinstance(text, str):
        text = _TCO.sub("", text)
    else:
        text = ""
    title = web_media.clean_title(text, limit=100)
    return title or f"X 图文 {post_id}"


def _entry(kind, position, ordinal, title, target):
    url, digest = target
    return {
        "kind": kind,
        "index": 0,
        "title": title,
        "ordinal": ordinal,
        "selection": f"{kind}.{position}.{digest}",
        "url": url,
    }


def _image_target(media):
    """Pick the declared HTTPS image address, one item per photo entity."""
    identity = _media_identity(media)
    for key in ("media_url_https", "media_url"):
        value = media.get(key)
        if isinstance(value, str) and value.strip().lower().startswith("https://"):
            target = _resource(value, identity, IMAGE_HOST)
            if target is not None:
                return target
    return None


def _video_target(media):
    """Pick the highest declared direct MP4 variant from ``video_info``."""
    info = media.get("video_info")
    if not isinstance(info, dict):
        return None
    variants = info.get("variants")
    if not isinstance(variants, list):
        return None
    identity = _media_identity(media)
    best = None
    best_bitrate = -1
    for variant in variants:
        if not isinstance(variant, dict):
            continue
        content_type = web_media.declared_type(str(variant.get("content_type") or ""))
        if content_type != "video/mp4":
            # HLS (application/x-mpegURL) and every other container is not a
            # direct file this path may fetch.
            continue
        target = _resource(variant.get("url"), identity, VIDEO_HOST)
        if target is None:
            continue
        bitrate = _bitrate(variant.get("bitrate"))
        if bitrate > best_bitrate:
            best = target
            best_bitrate = bitrate
    return best


def _bitrate(value):
    if isinstance(value, bool) or value is None:
        return 0
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return 0


def _media_identity(media):
    """Return the declared numeric media id when it is usable, else ``None``."""
    for key in ("id_str", "id"):
        value = media.get(key)
        if isinstance(value, bool) or value is None:
            continue
        text = str(value)
        if text.isdigit() and len(text) <= 32:
            return text
    return None


def _resource(url, identity, expected_host):
    """Validate one resource address; return ``(url, digest)`` or ``None``.

    Only HTTPS on the default port (or 443), without user information or a
    malformed port, on the exact expected media host is accepted.  The digest
    covers the stable media id when declared, else the canonical authority plus
    path, never the temporary query, so a re-read that only refreshes a
    signature yields the same selection.  A generic path without a stable id
    and without a file extension has no evidence of identity and is refused.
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
    if scheme != "https" or not host:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if parts.netloc.rsplit("@", 1)[-1].endswith(":"):
        return None
    if port is not None and port != 443:
        return None
    host = host.lower()
    if host != expected_host:
        return None
    path = parts.path or "/"
    query = parts.query
    target = f"{path}?{query}" if query else path
    if not all(0x20 < ord(char) < 0x7F for char in target):
        return None
    if identity is None and not _path_names_file(path, query):
        return None
    authority = f"[{host}]" if ":" in host else host
    normalized = urlunsplit((scheme, authority, path, query, ""))
    digest = _digest(identity or f"{authority}{path}")
    if digest is None:
        return None
    return normalized, digest


def _path_names_file(path, query):
    """True when the path alone names the file, not a query-selected object."""
    return not query or bool(posixpath.splitext(path)[1])


def _digest(value):
    try:
        encoded = value.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return hashlib.sha256(encoded).hexdigest()[:16]


def _selection_request(url):
    """Split an internal ``#media=`` address into its post and selection."""
    ref = gallery_ref(url)
    if ref is None:
        raise GalleryError(INVALID_URL)
    fragment = urlsplit(url).fragment
    if not fragment.startswith(_FRAGMENT):
        raise GalleryError(INVALID_SELECTION)
    selection = fragment[len(_FRAGMENT):]
    plain = selection.removesuffix(".gif") if selection.startswith("video.") else selection
    if not is_selection(plain):
        raise GalleryError(INVALID_SELECTION)
    return ref, selection


def _resource_host(host):
    return host in {IMAGE_HOST, VIDEO_HOST}


# ---------------------------------------------------------------------------
# Downloading one selected resource
# ---------------------------------------------------------------------------


def _download(item, title, stage, progress, pacer=None):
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
            filename = _filename(item, title, content_type)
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
        part.replace(stage / filename)
    except web_media.WebMediaError as error:
        _discard(part)
        if str(error) == web_media.PAGE_TOO_LARGE:
            raise GalleryError(MEDIA_TOO_LARGE) from error
        raise GalleryError(MEDIA_FAILED) from error
    except OSError as error:
        _discard(part)
        raise GalleryError(MEDIA_FAILED) from error
    except BaseException:
        _discard(part)
        raise
    return filename


def _filename(item, title, content_type):
    """Build one safe, kind-marked file name for the staging directory."""
    kind = item["kind"]
    ordinal = int(item["ordinal"])
    stem = web_media.safe_stem(title, KIND_LABELS[kind])
    marker = f"{KIND_LABELS[kind]}{ordinal}"
    subtype = web_media.declared_type(content_type).split("/", 1)[-1]
    extension = MIME_EXTENSIONS.get(subtype, "") or KIND_EXTENSIONS[kind]
    return f"{stem} {marker}{extension}"[:140].rstrip(" .")


def _discard(path):
    if path is None:
        return
    try:
        Path(path).unlink()
    except OSError:
        pass
