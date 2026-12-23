"""Read one public Kuaishou image post and download only the selected media.

A public Kuaishou mobile share page embeds the whole post as JSON in
``window.INIT_STATE``; this module reads that value with a plain JSON parser
and never runs a page script, follows an app link or handles a verification
challenge.  Only the candidate whose ``photoId`` exactly matches the requested
post is used, and a reply with several different posts is refused.

Everything on the wire goes through :mod:`web_media`: the same resolver and
public-address rule, the same DNS/TLS setup, the same body limits, the same
status and media-type checks and the same "same origin only" redirect rule.
Only the mobile share page host and the known ``yximgs.com`` media domains may
be opened; the per-item resource addresses stay inside this worker process and
are never put into a result entry, a queue record or a history row.  A queue
address is the canonical post address plus a ``#media=`` selection that names
the kind, the position and a digest of the resource identity.

The module has no Qt dependency.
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
from urllib.parse import unquote, urlsplit, urlunsplit

from . import web_media

# The mobile share page that renders ``window.INIT_STATE`` for one post id.
# The fixed reference implementation reads this address for image and video
# posts alike.
SHARE_PAGE = "https://m.gifshow.com/fw/photo/{post_id}"
PAGE_DOMAINS = frozenset({
    "kuaishou.com",
    "www.kuaishou.com",
    "m.gifshow.com",
    "c.kuaishou.com",
    "v.m.kuaishou.com",
    "v.m.chenzhongtech.com",
})
RESOURCE_DOMAINS = ("yximgs.com",)
DEFAULT_CDN = "p2.a.yximgs.com"
MAX_ITEMS = 50
MEDIA_KINDS = ("image", "audio")
KIND_LABELS = {"image": "图片", "audio": "背景音乐"}
KIND_PROGRESS = {"image": "图片", "audio": "背景音乐"}
KIND_FAMILIES = {"image": "image/", "audio": "audio/"}
KIND_EXTENSIONS = {"image": ".jpg", "audio": ".mp3"}
MIME_EXTENSIONS = {
    "avif": ".avif", "gif": ".gif", "heic": ".heic", "jpeg": ".jpg",
    "jpg": ".jpg", "m4a": ".m4a", "mov": ".mov", "mp3": ".mp3",
    "mp4": ".mp4", "mpeg": ".mp3", "oga": ".oga", "ogg": ".ogg",
    "opus": ".opus", "png": ".png", "wav": ".wav", "webm": ".webm",
    "webp": ".webp",
}

INVALID_URL = "快手图文仅支持 kuaishou.com 或 gifshow.com 的公开作品链接。"
PAGE_ACCESS = "该快手作品访问受限，无法识别。"
PAGE_FAILED = "无法读取快手分享页，请检查网络后重试。"
NO_DATA = "快手分享页没有返回作品数据，可能已删除或设为私密。"
LOGIN_REQUIRED = "该快手页面要求登录或人机验证，无法识别。"
CONFLICT = "快手页面包含多个不一致的作品，无法识别。"
ID_MISMATCH = "作品信息与链接不一致，请重新识别。"
NO_IMAGES = "图文作品中未找到可下载的图片，可能已删除或不是图文。"
TOO_MANY = "作品媒体超过 50 项，无法识别。"
SELECTION_CHANGED = "选中的媒体已不存在或已变化，请重新识别作品。"
INVALID_SELECTION = "媒体选择无效。"
RESOURCE_BLOCKED = "该媒体地址不允许下载。"
MEDIA_FAILED = "媒体下载失败，请重试。"
MEDIA_TYPE = "该地址不是可下载的图片或音频。"
MEDIA_TOO_LARGE = "媒体文件超过 256 MiB，无法下载。"
MEDIA_EMPTY = "媒体文件为空，无法下载。"

# A direct work id is ASCII only.  ``/short-video/<id>`` and
# ``/fw/photo/<id>`` are the only paths this reader accepts; short links such
# as ``v.kuaishou.com/...`` or ``/f/...`` keep their existing video route.
_SHORT_PATH = re.compile(r"/short-video/([A-Za-z0-9_-]{1,128})/?\Z")
_PHOTO_PATH = re.compile(r"/fw/photo/([A-Za-z0-9_-]{1,128})/?\Z")
_VIDEO_HOSTS = frozenset({"kuaishou.com", "www.kuaishou.com"})
_PHOTO_HOSTS = frozenset({
    "m.gifshow.com",
    "c.kuaishou.com",
    "v.m.kuaishou.com",
    "v.m.chenzhongtech.com",
})
_SELECTION = re.compile(r"(image|audio)\.(?:0|[1-9][0-9]{0,3})\.([0-9a-f]{16})\Z")
_INIT_STATE = re.compile(r"window\.INIT_STATE\s*=\s*")
_FRAGMENT = "media="
_HTML_TYPES = ("text/html", "application/xhtml+xml")
_CDN_HOST = re.compile(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?\Z")


from .platform_errors import PlatformError
class KuaishouError(PlatformError):
    """A fixed, displayable message that never echoes the source response."""


class NotGalleryVideo(Exception):
    """The trusted, same-id post is an ordinary video, not a gallery.

    This is a signal to the worker, not a displayable error: the worker turns
    it into a ``media_type='video'`` result frame so the entry page can fall
    back to its existing single-video inspection exactly once.
    """


@dataclass(frozen=True)
class PostRef:
    """One recognised image post: its id and canonical public address."""

    post_id: str
    canonical_url: str


def gallery_ref(url):
    """Return the image-post reference for ``url``, or ``None`` for other links.

    Only HTTPS on the default port, without user information or a malformed
    port, may pass; the path must be ``/short-video/<id>`` on
    ``kuaishou.com``/``www.kuaishou.com`` or ``/fw/photo/<id>`` on one of the
    known mobile hosts.  Tracking queries, a fragment and one trailing slash
    are dropped; the canonical address is always
    ``https://www.kuaishou.com/short-video/<id>``.  Short links and every
    other site keep their existing routing because this function rejects
    them.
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
    post_id = None
    if host in _VIDEO_HOSTS:
        match = _SHORT_PATH.fullmatch(parts.path)
        if match is not None:
            post_id = match.group(1)
    elif host in _PHOTO_HOSTS:
        match = _PHOTO_PATH.fullmatch(parts.path)
        if match is not None:
            post_id = match.group(1)
    if post_id is None:
        return None
    return PostRef(post_id, f"https://www.kuaishou.com/short-video/{post_id}")


def selection_url(post_url, selection):
    """Return the canonical post address plus the internal ``#media=`` choice."""
    ref = gallery_ref(post_url)
    if ref is None:
        raise KuaishouError(INVALID_URL)
    if not is_selection(selection):
        raise KuaishouError(INVALID_SELECTION)
    return f"{ref.canonical_url}#{_FRAGMENT}{selection}"


def is_selection(value):
    """True for a well-formed, URL-free media selection."""
    return isinstance(value, str) and _SELECTION.fullmatch(value) is not None


def inspect_gallery(post_url):
    """Read one public image post and return ``(title, entries)``.

    ``entries`` follows the atlas order: every image once, and the background
    music last when the reply explicitly declares one.  Each entry carries a
    continuous ``index``, a display ``title``, its ``media_kind`` and the
    ``selection`` string; no resource address is included.

    A trusted, same-id ordinary video raises :class:`NotGalleryVideo` instead.
    """
    ref = gallery_ref(post_url)
    if ref is None:
        raise KuaishouError(INVALID_URL)
    title, items = _read_gallery(ref)
    return title, [
        {
            "index": item["index"],
            "title": item["title"],
            "media_kind": item["kind"],
            "selection": item["selection"],
        }
        for item in items
    ]


def download_media(internal_url, stage, progress=None, *, pacer=None):
    """Download the one media item named by an internal ``#media=`` address.

    The post is read again and its identity is verified, so a stale selection
    fails instead of fetching a different resource.  Only that one resource is
    requested; the staging file is published by the existing download job.
    """
    ref, selection = _selection_request(internal_url)
    try:
        title, items = _read_gallery(ref)
    except NotGalleryVideo as error:
        raise KuaishouError(SELECTION_CHANGED) from error
    item = next(
        (entry for entry in items if entry["selection"] == selection), None
    )
    if item is None:
        raise KuaishouError(SELECTION_CHANGED)
    return _download(item, title, Path(stage), progress, **({"pacer": pacer} if pacer is not None else {}))


# ---------------------------------------------------------------------------
# Reading the post
# ---------------------------------------------------------------------------


def _read_gallery(ref):
    photo = _post_photo(_share_page(ref), ref.post_id)
    title = web_media.clean_title(photo.get("caption")) or f"快手图文 {ref.post_id}"
    return title, _media_items(photo)


def _share_page(ref):
    """Fetch the public mobile share page and return its decoded HTML text."""
    url = SHARE_PAGE.format(post_id=ref.post_id)
    try:
        _final, response = web_media.open_public(
            url,
            allow_query=False,
            accept="text/html,application/xhtml+xml",
            page=True,
            allowed=_page_host,
            message=PAGE_FAILED,
        )
    except web_media.RequestLimited as error:
        raise KuaishouError(str(error)) from error
    except web_media.WebMediaError as error:
        raise KuaishouError(PAGE_FAILED) from error
    try:
        web_media.check_request_limit(response)
        if response.status in {401, 403}:
            raise KuaishouError(PAGE_ACCESS)
        if response.status != 200:
            raise KuaishouError(PAGE_FAILED)
        content_type = response.headers.get("content-type", "")
        if web_media.declared_type(content_type) not in _HTML_TYPES:
            raise KuaishouError(PAGE_FAILED)
        encoding = response.headers.get("content-encoding", "identity")
        if encoding.strip().lower() not in {"", "identity"}:
            raise KuaishouError(PAGE_FAILED)
        body = web_media.read_body(response, web_media.HTML_LIMIT)
    finally:
        response.close()
    return web_media.decode_body(body, content_type)


def _init_state(text):
    """Parse ``window.INIT_STATE`` without evaluating any page script."""
    match = _INIT_STATE.search(text)
    if match is None:
        raise KuaishouError(LOGIN_REQUIRED if _challenge(text) else NO_DATA)
    try:
        data, _end = json.JSONDecoder().raw_decode(text, match.end())
    except ValueError as error:
        raise KuaishouError(LOGIN_REQUIRED if _challenge(text) else NO_DATA) from error
    if not isinstance(data, dict):
        raise KuaishouError(NO_DATA)
    return data


def _challenge(text):
    """True only for the fixed, visible verification markers of a share page."""
    lowered = text.lower()
    return "captcha" in lowered or "人机验证" in text or "验证码" in text


def _post_photo(text, post_id):
    """Return the one photo whose ``photoId`` exactly matches the request.

    Candidates are the top-level ``INIT_STATE`` entries that carry a ``photo``
    object.  A reply with several different ids is ambiguous and refused; a
    reply whose only ids differ from the request is an identity mismatch.

    Several copies that share the requested id are compared by their declared
    media, not by captions or other metadata.  Identical galleries stay usable
    (the first copy is used); different gallery resources, or a gallery next to
    an ordinary video, are an ambiguity and are refused.
    """
    data = _init_state(text)
    photos = []
    for value in data.values():
        if not isinstance(value, dict):
            continue
        photo = value.get("photo")
        if isinstance(photo, dict) and _photo_id(photo) is not None:
            photos.append(photo)
    if not photos:
        raise KuaishouError(LOGIN_REQUIRED if _challenge(text) else NO_DATA)
    ids = {_photo_id(photo) for photo in photos}
    if len(ids) > 1:
        raise KuaishouError(CONFLICT)
    if ids != {post_id}:
        raise KuaishouError(ID_MISMATCH)
    if len(photos) == 1:
        return photos[0]
    return _same_id_photo(photos)


def _same_id_photo(photos):
    """Pick the first copy only when every copy declares the same media."""
    galleries = []
    videos = []
    unknown = []
    for photo in photos:
        kind, signature = _copy_kind(photo)
        if kind == "gallery":
            galleries.append((photo, signature))
        elif kind == "video":
            videos.append(photo)
        else:
            unknown.append(photo)
    if galleries and videos:
        raise KuaishouError(CONFLICT)
    if galleries:
        signatures = {signature for _photo, signature in galleries}
        if len(signatures) > 1:
            raise KuaishouError(CONFLICT)
        return galleries[0][0]
    if videos:
        # Several copies with the same id and ordinary-video evidence describe
        # the same work; the first copy supplies its metadata.
        return videos[0]
    return unknown[0]


def _copy_kind(photo):
    """Classify one same-id copy as a gallery, an ordinary video or unknown."""
    atlas, declared = _atlas_object(photo)
    if declared:
        # An explicitly declared atlas is a gallery, even when its list is
        # empty or malformed; it must fail as a gallery instead of turning
        # into an ordinary video.
        return "gallery", _gallery_signature(atlas)
    if _video_evidence(photo):
        return "video", ()
    return "unknown", ()


def _declared_path(value, cdns, *, image=True):
    """Keep one valid variant per atlas slot, preserving the original ordinal."""
    if not isinstance(value, dict):
        return value
    keys = ("originalUrl", "originUrl", "url", "path") if image else ("url", "path")
    for key in keys:
        candidate = value.get(key)
        if isinstance(candidate, str) and _atlas_target(candidate, cdns):
            return candidate
    return None


def _gallery_signature(atlas):
    """Return the ordered media identity of one declared atlas.

    Only media identities are compared: captions, dimensions, CDN order and
    other metadata do not make two copies different.  Invalid or missing list
    entries are not media, so they are ignored just as the media builder skips
    them.
    """
    signature = []
    cdns = _cdn_candidates(atlas)
    paths = atlas.get("list")
    if isinstance(paths, list):
        for declared in paths:
            identity = _declared_identity(_declared_path(declared, cdns))
            if identity is not None:
                signature.append(("image", identity))
    music = _declared_path(atlas.get("music"), cdns, image=False)
    if isinstance(music, str) and music:
        identity = _declared_identity(music)
        if identity is not None:
            signature.append(("audio", identity))
    return tuple(signature)


def _declared_identity(declared):
    """Identity of one atlas entry without its temporary query signature."""
    if not isinstance(declared, str):
        return None
    text = declared.strip()
    if not text or "#" in text or any(char in text for char in "\r\n\t "):
        return None
    if text.lower().startswith(("http://", "https://")):
        try:
            parts = urlsplit(text)
            host = parts.hostname
        except (ValueError, UnicodeError):
            return None
        if not host:
            return None
        path = _relative_path(parts.path.lstrip("/"))
        if path is None:
            return None
        return ("absolute", host.lower(), path)
    if text.startswith("//"):
        return None
    path = _relative_path(text.partition("?")[0])
    if path is None:
        return None
    return ("atlas", path)


def _photo_id(photo):
    value = photo.get("photoId")
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return str(value)
    if isinstance(value, str) and value and len(value) <= 128:
        return value
    return None


def _media_items(photo):
    """Build the ordered entry list: atlas images, then the declared music."""
    atlas, declared = _atlas_object(photo)
    if not declared:
        if _video_evidence(photo):
            # A trusted, same-id ordinary video: let the worker fall back to
            # the existing single-video inspection exactly once.
            raise NotGalleryVideo
        raise KuaishouError(NO_IMAGES)
    cdns = _cdn_candidates(atlas)
    paths = [_declared_path(v, cdns) for v in _list(atlas.get("list"))]
    declared_images = [
        path for path in paths if isinstance(path, str) and path
    ] if isinstance(paths, list) else []
    if not declared_images:
        # An explicitly declared but empty or malformed atlas is still a
        # gallery: it fails as "no usable images" and never becomes a video.
        raise KuaishouError(NO_IMAGES)
    items = []
    for position, declared_path in enumerate(paths, start=1):
        if not isinstance(declared_path, str) or not declared_path:
            continue
        target = _atlas_target(declared_path, cdns)
        if target is None:
            continue
        items.append(_entry("image", position, f"图片 {position}", target))
        if len(items) > MAX_ITEMS:
            # A reply far over the limit is refused as a whole, so stop
            # building entries instead of walking a huge list.
            raise KuaishouError(TOO_MANY)
    if not any(item["kind"] == "image" for item in items):
        raise KuaishouError(NO_IMAGES)
    music = _declared_path(atlas.get("music"), cdns, image=False)
    if isinstance(music, str) and music:
        target = _atlas_target(music, cdns)
        if target is not None:
            items.append(_entry("audio", 0, "背景音乐", target))
    if len(items) > MAX_ITEMS:
        raise KuaishouError(TOO_MANY)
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


def _atlas_object(photo):
    """Return ``(atlas, declared)`` for the first atlas key that appears.

    An ``atlas`` key is "declared" even when its value is not a dictionary:
    such a malformed declaration must fail as a gallery rather than letting a
    VIDEO photo fall through to the ordinary-video route.
    """
    for key in ("ext_params", "extParams", None):
        source = photo if key is None else photo.get(key)
        if isinstance(source, dict) and "atlas" in source:
            atlas = source["atlas"]
            return (atlas if isinstance(atlas, dict) else {}), True
    return {}, False


def _atlas_data(photo):
    """Return the atlas declared at ``ext_params``/``extParams``/top level."""
    return _atlas_object(photo)[0]


def _video_evidence(photo):
    """True for ``photoType=VIDEO`` plus a declared ordinary video source."""
    if photo.get("photoType") != "VIDEO":
        return False
    if _manifest_url(photo) is not None:
        return True
    if _main_mv_url(photo) is not None:
        return True
    for key in ("photoUrl", "photoH265Url"):
        if _http_url(photo.get(key)):
            return True
    return False


def _manifest_url(photo):
    manifest = photo.get("manifest")
    if not isinstance(manifest, dict):
        return None
    for adaptation in _list(manifest.get("adaptationSet")):
        if not isinstance(adaptation, dict):
            continue
        for representation in _list(adaptation.get("representation")):
            if isinstance(representation, dict) and _http_url(representation.get("url")):
                return representation["url"]
    return None


def _main_mv_url(photo):
    """Return the first declared ``mainMvUrls[*].url`` ordinary-video source."""
    for entry in _list(photo.get("mainMvUrls")):
        if isinstance(entry, dict) and _http_url(entry.get("url")):
            return entry["url"]
    return None


def _http_url(value):
    """True only for a well-formed HTTP(S) URL with a host."""
    if not isinstance(value, str):
        return False
    text = value.strip()
    if not text or any(char in text for char in "\r\n\t "):
        return False
    try:
        parts = urlsplit(text)
        host = parts.hostname
    except (ValueError, UnicodeError):
        return False
    return parts.scheme.lower() in {"http", "https"} and bool(host)


def _list(value):
    return value if isinstance(value, list) else []


def _cdn_candidates(atlas):
    """Resolve the declared CDN hosts, keeping only trusted ones.

    The declared order is preserved.  Only when the reply declares no host at
    all does the reference default apply; a reply that declares only foreign
    hosts yields no candidate, so no image is offered.
    """
    declared = []
    value = atlas.get("cdn")
    if isinstance(value, str):
        declared.append(value)
    elif isinstance(value, list):
        declared.extend(entry for entry in value if isinstance(entry, str))
    for entry in _list(atlas.get("cdnList")):
        if isinstance(entry, dict) and isinstance(entry.get("cdn"), str):
            declared.append(entry["cdn"])
    hosts = []
    for raw in declared:
        host = _cdn_host(raw)
        if host is not None and host not in hosts:
            hosts.append(host)
    if not declared:
        return [DEFAULT_CDN]
    return hosts


def _cdn_host(value):
    host = value.strip().strip("/").lower()
    if not host or not _CDN_HOST.fullmatch(host):
        return None
    if not _resource_host(host):
        return None
    return host


def _atlas_target(declared, cdns):
    """Turn one atlas entry into ``(url, digest)`` or ``None``.

    A relative atlas path is resolved against every trusted declared CDN and
    its identity is the path alone, so the same path stays selectable when the
    reply switches between trusted CDN hosts.  An absolute URL keeps its host
    in the identity, so a changed host or path no longer matches.
    """
    text = declared.strip()
    if not text or "#" in text or any(char in text for char in "\r\n\t "):
        return None
    if text.lower().startswith(("http://", "https://")):
        return _absolute_target(text)
    if text.startswith("//"):
        # A protocol-relative address must not ride a trusted CDN host.
        return None
    path, separator, query = text.partition("?")
    normalized = _relative_path(path)
    if normalized is None:
        return None
    if separator and not posixpath.splitext(normalized)[1]:
        # A generic endpoint whose file is decided by the query has no stable
        # identity and is not offered.
        return None
    digest = _digest(f"atlas:{normalized}")
    if digest is None:
        return None
    for cdn in cdns:
        url = f"https://{cdn}/{normalized}"
        if separator:
            url += f"?{query}"
        if _safe_resource(url):
            return url, digest
    return None


def _absolute_target(text):
    try:
        parts = urlsplit(text)
        host = parts.hostname
        port = parts.port
    except (ValueError, UnicodeError):
        return None
    scheme = parts.scheme.lower()
    if scheme != "https" or not host or parts.fragment:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if parts.netloc.rsplit("@", 1)[-1].endswith(":"):
        return None
    if port is not None and port != 443:
        return None
    host = host.lower()
    if not _resource_host(host):
        return None
    path = _relative_path(parts.path.lstrip("/"))
    if path is None:
        return None
    if parts.query and not posixpath.splitext(path)[1]:
        return None
    digest = _digest(f"{host}/{path}")
    if digest is None:
        return None
    authority = f"[{host}]" if ":" in host else host
    url = urlunsplit((scheme, authority, f"/{path}", parts.query, ""))
    if not _safe_resource(url):
        return None
    return url, digest


def _relative_path(path):
    """Validate an atlas path and return it without a leading slash."""
    text = path.lstrip("/")
    if not text or "\\" in text:
        return None
    try:
        text.encode("ascii")
    except UnicodeEncodeError:
        return None
    if any(not (0x20 < ord(char) < 0x7F) for char in text):
        return None
    segments = text.split("/")
    for segment in segments:
        decoded = unquote(segment)
        if decoded in {"", ".", ".."} or "/" in decoded or "\\" in decoded:
            return None
        if any(ord(char) <= 0x20 or ord(char) == 0x7F for char in decoded):
            return None
    return text


def _safe_resource(url):
    """Check one resolved address against the shared request-target rule."""
    try:
        parts = urlsplit(url)
        host = parts.hostname
        port = parts.port
    except (ValueError, UnicodeError):
        return False
    if parts.scheme.lower() != "https" or not host:
        return False
    if parts.username is not None or parts.password is not None:
        return False
    if parts.netloc.rsplit("@", 1)[-1].endswith(":"):
        return False
    if port is not None and port != 443:
        return False
    if not _resource_host(host.lower()):
        return False
    target = parts.path or "/"
    if parts.query:
        target = f"{target}?{parts.query}"
    return all(0x20 < ord(char) < 0x7F for char in target)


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
        raise KuaishouError(INVALID_URL)
    fragment = urlsplit(url).fragment
    if not fragment.startswith(_FRAGMENT):
        raise KuaishouError(INVALID_SELECTION)
    selection = fragment[len(_FRAGMENT):]
    if not is_selection(selection):
        raise KuaishouError(INVALID_SELECTION)
    return ref, selection


def _page_host(host):
    return host in PAGE_DOMAINS


def _resource_host(host):
    return any(host == domain or host.endswith(f".{domain}") for domain in RESOURCE_DOMAINS)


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
        raise KuaishouError(MEDIA_FAILED) from error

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
                raise KuaishouError(MEDIA_FAILED)
            encoding = response.headers.get("content-encoding", "identity")
            if encoding.strip().lower() not in {"", "identity"}:
                raise KuaishouError(MEDIA_FAILED)
            content_type = response.headers.get("content-type", "")
            if not web_media.declared_type(content_type).startswith(family):
                raise KuaishouError(MEDIA_TYPE)
            length = response.content_length
            needs_check = length is None or response.chunked
            if length is not None and length > web_media.MEDIA_LIMIT:
                raise KuaishouError(MEDIA_TOO_LARGE)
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
            raise KuaishouError(MEDIA_EMPTY)
        if length is not None and total != length:
            raise KuaishouError(MEDIA_FAILED)
        if needs_check:
            try:
                web_media.verify_media_integrity(part, filename)
            except web_media.WebMediaError as error:
                raise KuaishouError(str(error)) from error
        part.replace(stage / filename)
    except web_media.WebMediaError as error:
        _discard(part)
        if str(error) == web_media.PAGE_TOO_LARGE:
            raise KuaishouError(MEDIA_TOO_LARGE) from error
        raise KuaishouError(MEDIA_FAILED) from error
    except OSError as error:
        _discard(part)
        raise KuaishouError(MEDIA_FAILED) from error
    except BaseException:
        _discard(part)
        raise
    return filename


def _filename(item, title, content_type):
    """Build one safe, kind-marked file name for the staging directory."""
    kind = item["kind"]
    position = int(item["selection"].split(".")[1])
    stem = web_media.safe_stem(title, KIND_LABELS[kind])
    if kind == "audio":
        marker = KIND_LABELS[kind]
    else:
        marker = f"{KIND_LABELS[kind]}{position}"
    subtype = web_media.declared_type(content_type).split("/", 1)[-1]
    extension = MIME_EXTENSIONS.get(subtype, "") or KIND_EXTENSIONS[kind]
    if kind == "audio" and extension == ".mp4":
        # An MP4 audio container is stored with its audio extension.
        extension = ".m4a"
    return f"{stem} {marker}{extension}"[:140].rstrip(" .")


def _discard(path):
    if path is None:
        return
    try:
        Path(path).unlink()
    except OSError:
        pass
