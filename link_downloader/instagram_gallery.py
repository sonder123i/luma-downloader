"""Read one public Instagram post and download only the selected media.

The post is read through the locked yt-dlp ``InstagramIE`` and its own public
anonymous access path; no cookie jar, browser profile, generated signature or
invented API is used.  The locked call path is:

    InstagramIE._real_extract(url)
      -> InstagramIE._download_json('.../web/get_ruling_for_content/')      # accessibility check
      -> InstagramIE._download_json('https://www.instagram.com/api/graphql') # PolarisLoggedOutDesktopWWWPostRootContentQuery
         (or the logged-out ``/p/<code>`` webpage when the GraphQL answer is empty)
      -> traverse_obj(media, ('if_not_gated_logged_out', {dict}))            # the structured post
      -> InstagramIE._extract_product(product_info, video_id=..., get_comments=False)

The locked extractor throws ``raise_no_formats('There is no video in this
post')`` right after that last call for a photo-only post, so the structured
post must be captured *before* it.  This module therefore uses one
single-instance subclass of the locked extractor that records the argument of
``_extract_product`` and then calls the original implementation.  The locked
source itself is never modified and nothing is patched globally.

Only the returned post's own media is used: the single image of one post comes
from ``image_versions2.candidates`` and a carousel from ``carousel_media``, in
first-post order.  Quoted posts, recommended posts and a video's own cover
picture are never expanded into the list.  Every visible item that cannot be
offered is counted in the inspection's ``unavailable`` attribute instead of
being silently dropped.

Everything on the wire for the selected file goes through :mod:`web_media`:
the same resolver and public-address rule, DNS/TLS setup, body limits, status
and media-type checks and the same "same origin only" redirect rule.  Only
``cdninstagram.com`` and its real sub-domains may be opened.  The per-item
resource address stays inside this worker process and is never put into a
result entry, a queue record or a history row: a queue address is the
canonical post address plus a ``#media=`` selection that names the kind, the
original carousel position and a digest of the stable resource identity (the
media id when declared, plus the authority and path).

The module has no Qt dependency.
"""

from __future__ import annotations

import hashlib
import re
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from . import web_media

PAGE_DOMAINS = frozenset({"instagram.com", "www.instagram.com"})
MEDIA_HOST = "cdninstagram.com"
MAX_ITEMS = 50
MEDIA_KINDS = ("image", "video")
KIND_LABELS = {"image": "图片", "video": "视频"}
KIND_PROGRESS = {"image": "图片", "video": "视频"}
KIND_FAMILIES = {"image": "image/", "video": "video/"}
KIND_EXTENSIONS = {"image": ".jpg", "video": ".mp4"}
MIME_EXTENSIONS = {
    "avif": ".avif", "gif": ".gif", "heic": ".heic", "jpeg": ".jpg",
    "jpg": ".jpg", "m4v": ".mp4", "mov": ".mov", "mp4": ".mp4",
    "mpeg": ".mp4", "png": ".png", "webm": ".webm", "webp": ".webp",
}

INVALID_URL = "Instagram 图文仅支持 instagram.com 或 www.instagram.com 的公开帖子链接。"
PAGE_FAILED = "无法读取 Instagram 帖子，请检查网络后重试。"
LOGIN_REQUIRED = "该 Instagram 帖子要求登录或受保护，无法读取。"
RATE_LIMITED = "该 Instagram 帖子暂时受限，请稍后重试。"
NO_DATA = "Instagram 帖子没有返回内容，可能已删除或设为私密。"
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

# ``/p/<shortcode>`` on one of the two known hosts.  The shortcode is ASCII
# only; an encoded separator, an extra path segment or a look-alike host keeps
# its existing routing.
_SHORTCODE = r"[A-Za-z0-9_-]{1,40}"
_POST_PATH = re.compile(rf"/p/({_SHORTCODE})/?\Z")
# ``<kind>.<position>.<digest>``; the position is the original carousel slot
# and the digest covers the stable resource identity, never the query.
_SELECTION = re.compile(r"(image|video)\.(?:0|[1-9][0-9]{0,3})\.([0-9a-f]{16})\Z")
_FRAGMENT = "media="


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
    """One recognised post: its shortcode and canonical public address."""

    post_id: str
    canonical_url: str


def gallery_ref(url):
    """Return the post reference for ``url``, or ``None`` for other links.

    Only HTTPS on the default port (or an explicit 443), without user
    information or a malformed port, may pass; the path must be
    ``/p/<ascii shortcode>`` with at most one trailing slash on exactly
    ``instagram.com`` or ``www.instagram.com``.  A query or fragment is
    dropped by normalization.  ``/reels/``, ``/tv/``, ``/stories/``, profile
    pages, look-alike hosts and every other site keep their existing routing
    because this function rejects them.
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
    match = _POST_PATH.fullmatch(parts.path)
    if match is None:
        return None
    post_id = match.group(1)
    return PostRef(post_id, f"https://www.instagram.com/p/{post_id}/")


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
    offered (a video without a direct MP4, a foreign host, an unusable photo)
    is counted in the returned object's ``unavailable`` attribute (see
    :class:`Inspection`).

    A trusted, same-id post with video evidence but no original-post photo
    raises :class:`NotGalleryVideo` instead.
    """
    ref = gallery_ref(post_url)
    if ref is None:
        raise GalleryError(INVALID_URL)
    product = _product(ref.post_id)
    _check_identity(product, ref.post_id)
    title, items, unavailable = _read(product, ref.post_id)
    entries = [
        {
            "index": item["index"],
            "title": item["title"],
            "media_kind": item["kind"],
            "selection": item["selection"],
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
    try:
        product = _product(ref.post_id)
        _check_identity(product, ref.post_id)
        title, items, _unavailable = _read(product, ref.post_id)
    except NotGalleryVideo as error:
        raise GalleryError(SELECTION_CHANGED) from error
    item = next(
        (entry for entry in items if entry["selection"] == selection), None
    )
    if item is None:
        raise GalleryError(SELECTION_CHANGED)
    return _download(item, title, Path(stage), progress, **({"pacer": pacer} if pacer is not None else {}))


# ---------------------------------------------------------------------------
# Reading the post through the locked extractor
# ---------------------------------------------------------------------------

_IE_CLASS = None


class _CapturedSignal(Exception):
    """The internal signal that carries one captured structured post out.

    The capture subclass answers with this signal instead of letting the
    locked ``_extract_product`` run on the captured data: the locked
    implementation converts the root and every carousel child's ``pk`` with a
    base-N conversion whose loop never terminates for a negative id.  Only
    :func:`_fetch_product` handles this signal; nothing else in the locked
    extractor ever sees it.
    """

    def __init__(self, product):
        super().__init__()
        self.product = product
        self._data = product if isinstance(product, dict) else {}

    def get(self, key, default=None):
        """Read one field of the captured post."""
        return self._data.get(key, default)


def _gallery_ie_class():
    """Return the single-instance subclass that captures the structured post.

    The subclass records the argument the locked extractor passes to
    ``_extract_product`` and answers with its own internal signal, so the
    locked media post-processing never runs on the captured data.  The locked
    implementation is never called and no attribute of the locked module is
    ever replaced.
    """
    global _IE_CLASS
    if _IE_CLASS is None:
        from yt_dlp.extractor.instagram import InstagramIE

        class _GalleryIE(InstagramIE):
            """One locked extractor instance that records the structured post."""

            def __init__(self, downloader=None):
                super().__init__(downloader)
                self.product = None
                self._locked_running = False

            def _real_extract(self, url):
                # The locked anonymous read is kept unchanged; the flag only
                # tells the capture below that the locked code is the caller.
                self._locked_running = True
                try:
                    return super()._real_extract(url)
                finally:
                    self._locked_running = False

            def _extract_product(self, product_info, video_id=None, get_comments=True):
                # Capture on the way in and answer with the internal signal:
                # the locked conversion of the root and of every carousel
                # child's pk must never see this data.
                self.product = product_info
                signal = _CapturedSignal(product_info)
                if self._locked_running:
                    # Leave the locked extraction right here.
                    raise signal
                return signal

        _IE_CLASS = _GalleryIE
    return _IE_CLASS


def _fetch_product(post_id):
    """Return the structured post data of one public post.

    This is the single seam for independent offline tests: production keeps
    it unchanged, while a test may replace this module attribute with a
    function that returns one structured post object for a post id.

    The locked extractor is driven through its own public anonymous path and
    the structured post is captured on the way into ``_extract_product``.  The
    capture subclass answers with its own internal signal, so the locked
    media post-processing -- and with it the locked base-N conversion of the
    root and of every carousel child's ``pk``, whose loop never terminates
    for a negative id -- never runs on the captured data.  Only this function
    handles that signal, and the captured ids are checked here before
    anything else uses them.
    """
    from yt_dlp import YoutubeDL

    options = {
        "quiet": True,
        "noprogress": True,
        "cachedir": False,
        "socket_timeout": 12,
        "noplaylist": True,
        "logger": _QuietLogger(),
        # A photo-only post has no formats; the locked extractor would raise
        # its "no video" error right after the structured post was captured.
        "ignore_no_formats_error": True,
    }
    url = f"https://www.instagram.com/p/{post_id}/"
    with YoutubeDL(options) as engine:
        extractor = _gallery_ie_class()(engine)
        extractor.initialize()
        try:
            extractor._real_extract(url)
        except _CapturedSignal as signal:
            # The capture subclass answered with its own signal instead of
            # letting the locked media post-processing run.  This is the only
            # place that handles it.
            product = signal.product
        except Exception:
            # Only an error raised before the structured post was captured is
            # fatal; the locked "no video in this post" error comes after it.
            if extractor.product is None:
                raise
            product = extractor.product
        else:
            product = extractor.product
    if product is None:
        return None
    # The captured data never reached the locked conversion, so every media id
    # it declares is checked here: a hostile id is refused, not converted.
    _refuse_hostile_media_ids(product)
    return product


def _product(post_id):
    """Fetch and normalise the structured post of one shortcode."""
    try:
        raw = _fetch_product(post_id)
    except GalleryError:
        raise
    except Exception as error:
        raise GalleryError(_fetch_error(error)) from error
    product = _normalize(raw)
    if not product:
        raise GalleryError(NO_DATA)
    return product


def _normalize(raw):
    """Accept the structured post itself or a wrapper around it."""
    if isinstance(raw, list):
        raw = raw[0] if raw else None
    if not isinstance(raw, dict) or not raw:
        return None
    nested = raw.get("if_not_gated_logged_out")
    if isinstance(nested, dict) and nested:
        return nested
    if isinstance(nested, list) and nested and isinstance(nested[0], dict):
        return nested[0]
    return raw


def _fetch_error(error):
    """Map an extractor failure to one fixed message without echoing it."""
    text = str(error).lower()
    name = type(error).__name__.lower()
    if "rate-limit" in text or "rate limit" in text or "429" in text or "too many requests" in text:
        return RATE_LIMITED
    if "loginrequired" in name:
        return LOGIN_REQUIRED
    if "empty media response" in text:
        return NO_DATA
    if any(
        hint in text
        for hint in (
            "registered users", "only available for", "restricted video",
            "requires login", "sign in",
        )
    ):
        return LOGIN_REQUIRED
    if any(
        hint in text
        for hint in (
            "not found", "404", "410",
            "no longer available", "tombstone", "deleted", "unavailable",
        )
    ):
        return NO_DATA
    if "login" in text:
        return LOGIN_REQUIRED
    return PAGE_FAILED


def _pk_to_id(pk):
    """Convert a numeric media id to its shortcode with the locked helper."""
    from yt_dlp.extractor.instagram import _pk_to_id as locked_pk_to_id

    return locked_pk_to_id(pk)


def _id_to_pk(shortcode):
    """Convert a shortcode to its numeric media id with the locked helper."""
    from yt_dlp.extractor.instagram import _id_to_pk as locked_id_to_pk

    return locked_id_to_pk(shortcode)


def _refuse_hostile_media_ids(product):
    """Refuse a post whose own media ids cannot be converted safely.

    The locked base-N conversion of a negative id never terminates, so a
    hostile id is refused here, before anything tries to convert it.  The
    root id and every carousel child's own id are checked; a child id is
    never converted by this module either.
    """
    if not isinstance(product, dict):
        return
    _check_media_id(product.get("pk"))
    carousel = product.get("carousel_media")
    if isinstance(carousel, list):
        for child in carousel:
            if isinstance(child, dict):
                _check_media_id(child.get("pk"))


def _check_media_id(value):
    """Accept only a usable, positive media id; refuse everything else."""
    if value is None:
        return
    if isinstance(value, bool):
        raise GalleryError(ID_MISMATCH)
    if isinstance(value, int):
        if value <= 0:
            raise GalleryError(ID_MISMATCH)
        return
    if isinstance(value, str):
        text = value.split("_")[0]
        if not (text.isascii() and text.isdigit()):
            raise GalleryError(ID_MISMATCH)
        if int(text) <= 0:
            raise GalleryError(ID_MISMATCH)
        return
    raise GalleryError(ID_MISMATCH)


def _check_identity(product, post_id):
    """Reject a post whose own ids are missing, contradictory or different.

    The proof comes from the response itself: its own ``code``/``shortcode``
    and its own ``pk``.  The requested address is never used as the proof.
    A ``pk`` that is present but not a usable media id is a broken identity,
    not missing evidence: a valid code never excuses it.
    """
    codes = set()
    for key in ("code", "shortcode"):
        value = product.get(key)
        if isinstance(value, str) and value:
            codes.add(value)
    pk = product.get("pk")
    pk_value = None
    if "pk" in product and not isinstance(pk, bool) and pk is not None:
        # A present but unusable pk: refuse instead of ignoring it.
        _check_media_id(pk)
        pk_value = int(str(pk).split("_")[0])
        try:
            codes.add(_pk_to_id(pk_value))
        except Exception as error:  # noqa: BLE001 - a bad id is no evidence.
            raise GalleryError(ID_MISMATCH) from error
    if not codes:
        raise GalleryError(ID_MISMATCH)
    if len(codes) > 1:
        # The response names two different posts at once.
        raise GalleryError(ID_MISMATCH)
    code = next(iter(codes))
    if code != post_id:
        raise GalleryError(ID_MISMATCH)
    if pk_value is not None:
        try:
            decoded = _id_to_pk(code)
        except Exception as error:  # noqa: BLE001 - a bad id is no evidence.
            raise GalleryError(ID_MISMATCH) from error
        if int(decoded) != int(pk_value):
            raise GalleryError(ID_MISMATCH)
    return code


# ---------------------------------------------------------------------------
# Reading the post's own media
# ---------------------------------------------------------------------------


def _read(product, post_id, *, posters=False):
    """Build the ordered entry list from the post's own media only."""
    title = _title(product, post_id)
    carousel = product.get("carousel_media")
    if "carousel_media" in product:
        # The post declares a carousel.  Its own children are the only media
        # of that carousel: an empty or malformed list is an empty carousel,
        # never the parent's own cover picture.
        if not isinstance(carousel, list):
            raise GalleryError(NO_MEDIA)
        if len(carousel) > MAX_ITEMS:
            raise GalleryError(TOO_MANY)
        # The original carousel slot is kept, so a malformed entry never
        # shifts the position of the entries after it.
        media = [
            (slot, item) for slot, item in enumerate(carousel, start=1)
            if isinstance(item, dict)
        ]
        malformed = len(carousel) - len(media)
    else:
        media = [(1, product)]
        malformed = 0
    kinds = [_media_kind(item) for _slot, item in media]
    if media and all(kind == "video" for kind in kinds):
        # Video evidence without an original-post photo: let the worker fall
        # back to the existing single-video inspection exactly once.
        raise NotGalleryVideo
    items = []
    unavailable = malformed
    counters = {"image": 0, "video": 0}
    for position, item in media:
        kind = _media_kind(item)
        if kind is None:
            unavailable += 1
            continue
        counters[kind] += 1
        target = _image_target(item) if kind == "image" else _video_target(item)
        if target is None:
            # A visible item that cannot be offered is counted, never
            # silently omitted from a supposedly complete gallery.
            unavailable += 1
            continue
        url, digest = target
        items.append({
            "kind": kind,
            "index": 0,
            "title": f"{KIND_LABELS[kind]} {counters[kind]}",
            "position": position,
            "selection": f"{kind}.{position}.{digest}",
            "url": url,
        })
        if posters and kind == "video" and (poster := _image_target(item)):
            items[-1]["poster"] = poster[0]
    if not items:
        raise GalleryError(NO_MEDIA)
    if len(items) > MAX_ITEMS:
        raise GalleryError(TOO_MANY)
    for index, entry in enumerate(items, start=1):
        entry["index"] = index
    return title, items, unavailable


def _media_kind(item):
    """Return ``image``, ``video`` or ``None`` for one media entry.

    A non-empty ``video_versions`` always wins: a video also carries the
    cover picture in ``image_versions2``, so a declared image type next to
    real video versions must never offer that cover as a picture.
    """
    if item.get("video_versions"):
        return "video"
    media_type = item.get("media_type")
    if isinstance(media_type, bool):
        media_type = None
    if isinstance(media_type, int):
        if media_type == 1:
            return "image"
        if media_type == 2:
            return "video"
    if isinstance(media_type, str):
        if media_type == "1":
            return "image"
        if media_type == "2":
            return "video"
    if item.get("image_versions2"):
        return "image"
    return None


def _title(product, post_id):
    caption = product.get("caption")
    text = ""
    if isinstance(caption, dict):
        value = caption.get("text")
        if isinstance(value, str):
            text = value
    elif isinstance(caption, str):
        text = caption
    title = web_media.clean_title(text, limit=100)
    if title:
        return title
    user = product.get("user")
    if isinstance(user, dict):
        for key in ("username", "full_name"):
            value = user.get(key)
            if isinstance(value, str) and value.strip():
                return web_media.clean_title(value, limit=100)
    return f"Instagram 图文 {post_id}"


def _image_target(item):
    """Pick the best legal pixel candidate of one image."""
    versions = item.get("image_versions2")
    if not isinstance(versions, dict):
        return None
    candidates = versions.get("candidates")
    if not isinstance(candidates, list):
        return None
    best = None
    best_pixels = -1
    identity = _media_identity(item)
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        width = candidate.get("width")
        height = candidate.get("height")
        if isinstance(width, bool) or isinstance(height, bool):
            continue
        if not isinstance(width, int) or not isinstance(height, int):
            continue
        if width <= 0 or height <= 0:
            continue
        url = _resource(candidate.get("url"))
        if url is None:
            continue
        pixels = width * height
        if pixels > best_pixels:
            best = (url, identity, candidate)
            best_pixels = pixels
    if best is None:
        return None
    url, identity, candidate = best
    digest = _digest(identity, _authority_path(url))
    if digest is None:
        return None
    return url, digest


def _video_target(item):
    """Pick the legal direct MP4 of one video."""
    versions = item.get("video_versions")
    if not isinstance(versions, list):
        return None
    identity = _media_identity(item)
    best = None
    best_pixels = -1
    for version in versions:
        if not isinstance(version, dict):
            continue
        url = _resource(version.get("url"))
        if url is None:
            continue
        if not _direct_mp4(url):
            continue
        width = version.get("width")
        height = version.get("height")
        pixels = 0
        if isinstance(width, int) and not isinstance(width, bool) and width > 0:
            pixels = width
        if isinstance(height, int) and not isinstance(height, bool) and height > 0:
            pixels *= height
        if pixels > best_pixels:
            best = url
            best_pixels = pixels
    if best is None:
        return None
    digest = _digest(identity, _authority_path(best))
    if digest is None:
        return None
    return best, digest


def _direct_mp4(url):
    """True only for a direct MP4 file address."""
    path = urlsplit(url).path or ""
    return path.lower().endswith(".mp4")


def _media_identity(item):
    """Return the stable media id when declared, else ``None``."""
    for key in ("pk", "id"):
        value = item.get(key)
        if isinstance(value, bool) or value is None:
            continue
        text = str(value).split("_")[0]
        if text.isdigit() and len(text) <= 24:
            return text
    return None


def _resource(url):
    """Validate one resource address; return it unchanged or ``None``.

    Only HTTPS on the default port (or 443), without user information or a
    malformed port, on ``cdninstagram.com`` or one of its real sub-domains is
    accepted.  The path and the query are kept exactly as the post declared
    them, so a signed address is never rewritten.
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
    if parts.scheme.lower() != "https" or not host:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if parts.netloc.rsplit("@", 1)[-1].endswith(":"):
        return None
    if port is not None and port != 443:
        return None
    host = host.lower()
    if not _allowed_host(host):
        return None
    path = parts.path or "/"
    target = f"{path}?{parts.query}" if parts.query else path
    if not all(0x20 < ord(char) < 0x7F for char in target):
        return None
    return urlunsplit(("https", host, path, parts.query, ""))


def _allowed_host(host):
    """True only for ``cdninstagram.com`` and its real sub-domains."""
    if not isinstance(host, str) or not host.isascii():
        return False
    host = host.lower()
    return host == MEDIA_HOST or host.endswith("." + MEDIA_HOST)


def _authority_path(url):
    """Return the authority and path of one address, never its query."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    authority = f"[{host}]" if ":" in host else host
    return f"{authority}{parts.path or '/'}"


def _digest(identity, authority_path):
    """Return the 16 hex character digest of one resource identity."""
    value = f"{identity or ''}|{authority_path}"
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
    if not is_selection(selection):
        raise GalleryError(INVALID_SELECTION)
    return ref, selection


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
            allowed=_allowed_host,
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
    ordinal = int(item["position"])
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
