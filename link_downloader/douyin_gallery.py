"""Read one public Douyin image post and download only the selected media.

A public Douyin share page returns the whole post as JSON inside
``window._ROUTER_DATA``; this module reads that value with a plain JSON parser
and never runs a page script, follows an app link or handles a verification
challenge.  The reply is used only after the embedded ``aweme_id`` matches the
requested post.

Everything on the wire goes through :mod:`web_media`: the same resolver and
public-address rule, the same DNS/TLS setup, the same body limits, the same
status and media-type checks and the same "same origin only" redirect rule.
Only the share page host and the three known media domains may be opened; the
per-item resource addresses stay inside this worker process and are never put
into a result entry, a queue record or a history row.  A queue address is the
canonical post address plus a ``#media=`` selection that names the kind, the
position and a digest of the resource identity.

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

# The share page that renders ``_ROUTER_DATA`` for one post id.  The fixed
# reference implementation reads this address for video and image posts alike.
SHARE_PAGE = "https://www.iesdouyin.com/share/video/{post_id}/"
PAGE_DOMAINS = frozenset({
    "douyin.com",
    "www.douyin.com",
    "m.douyin.com",
    "iesdouyin.com",
    "www.iesdouyin.com",
})
RESOURCE_DOMAINS = ("byteimg.com", "douyinpic.com", "douyinvod.com")
MAX_ITEMS = 50
MEDIA_KINDS = ("image", "live", "audio")
KIND_LABELS = {"image": "图片", "live": "实况", "audio": "背景音乐"}
KIND_PROGRESS = {"image": "图片", "live": "实况视频", "audio": "背景音乐"}
KIND_FAMILIES = {"image": "image/", "live": "video/", "audio": "audio/"}
KIND_EXTENSIONS = {"image": ".jpg", "live": ".mp4", "audio": ".mp3"}
MIME_EXTENSIONS = {
    "avif": ".avif", "gif": ".gif", "heic": ".heic", "jpeg": ".jpg",
    "jpg": ".jpg", "m4a": ".m4a", "mov": ".mov", "mp3": ".mp3",
    "mp4": ".mp4", "mpeg": ".mp3", "oga": ".oga", "ogg": ".ogg",
    "opus": ".opus", "png": ".png", "wav": ".wav", "webm": ".webm",
    "webp": ".webp",
}

INVALID_URL = "抖音图文仅支持 douyin.com 或 iesdouyin.com 的公开图文链接。"
PAGE_ACCESS = "该抖音作品访问受限，无法识别。"
PAGE_FAILED = "无法读取抖音分享页，请检查网络后重试。"
NO_DATA = "抖音分享页没有返回作品数据，可能已删除或设为私密。"
NOT_GALLERY = "这个作品不是图文，无法识别。"
NO_IMAGES = "图文作品中没有找到可下载的图片。"
ID_MISMATCH = "作品信息与链接不一致，请重新识别。"
TOO_MANY = "作品媒体超过 50 项，无法识别。"
SELECTION_CHANGED = "选中的媒体已不存在或已变化，请重新识别作品。"
INVALID_SELECTION = "媒体选择无效。"
RESOURCE_BLOCKED = "该媒体地址不允许下载。"
MEDIA_FAILED = "媒体下载失败，请重试。"
MEDIA_TYPE = "该地址不是可下载的图片、视频或音频。"
MEDIA_TOO_LARGE = "媒体文件超过 256 MiB，无法下载。"
MEDIA_EMPTY = "媒体文件为空，无法下载。"

_POST_PATH = re.compile(r"/(?:share/)?(note|slides)/([1-9][0-9]{0,24})/?\Z")
_SELECTION = re.compile(r"(image|live|audio)\.(?:0|[1-9][0-9]{0,3})\.([0-9a-f]{16})\Z")
_ROUTER_DATA = re.compile(r"window\._ROUTER_DATA\s*=\s*")
_FRAGMENT = "media="
_HTML_TYPES = ("text/html", "application/xhtml+xml")


from .platform_errors import PlatformError
class GalleryError(PlatformError):
    """A fixed, displayable message that never echoes the source response."""


@dataclass(frozen=True)
class PostRef:
    """One recognised image post: its id and canonical public address."""

    post_id: str
    canonical_url: str


def gallery_ref(url):
    """Return the image-post reference for ``url``, or ``None`` for other links.

    Only HTTPS on the default port, without user information or a malformed
    port, may pass; the path must be ``/(share/)?(note|slides)/<digits>`` on a
    known Douyin host.  Ordinary ``/video/`` paths, short links and every other
    site keep their existing routing because this function rejects them.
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
    if host not in PAGE_DOMAINS:
        return None
    match = _POST_PATH.fullmatch(parts.path)
    if match is None:
        return None
    post_id = match.group(2)
    return PostRef(post_id, f"https://www.douyin.com/{match.group(1)}/{post_id}")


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
    """Read one public image post and return ``(title, entries)``.

    ``entries`` follows the post order: every image once (its alternative
    formats are one item), a declared live photo directly after its image and
    the background music last.  Each entry carries a continuous ``index``, a
    display ``title``, its ``media_kind`` and the ``selection`` string; no
    resource address is included.
    """
    ref = gallery_ref(post_url)
    if ref is None:
        raise GalleryError(INVALID_URL)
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
    title, items = _read_gallery(ref)
    item = next(
        (entry for entry in items if entry["selection"] == selection), None
    )
    if item is None:
        raise GalleryError(SELECTION_CHANGED)
    return _download(item, title, Path(stage), progress, **({"pacer": pacer} if pacer is not None else {}))


# ---------------------------------------------------------------------------
# Reading the post
# ---------------------------------------------------------------------------


def _read_item(ref, *, attempts=3):
    """Fetch and parse one Douyin item, retrying brief empty-shell responses."""
    last = None
    for attempt in range(attempts):
        try:
            return _post_item(_router_data(_share_page(ref)), ref.post_id)
        except GalleryError as error:
            if str(error) != NO_DATA:
                raise
            last = error
            if attempt + 1 < attempts:
                time.sleep(0.4)
    raise last or GalleryError(NO_DATA)


def _best_cover(video, addresses):
    """Prefer an uncropped cover URL over a 300x400 cropped thumbnail."""
    cover_re = re.compile(r"^https://[a-zA-Z0-9.-]+\.(?:douyinpic|byteimg)\.com/")
    pick = lambda field: next((url for url in addresses(field) if cover_re.match(url)), None)
    cover = pick("cover")
    cover_obj = video.get("cover") if isinstance(video.get("cover"), dict) else {}
    raw_obj = video.get("dynamic_cover") if isinstance(video.get("dynamic_cover"), dict) else {}
    if raw_obj.get("uri") and raw_obj.get("uri") == cover_obj.get("uri"):
        return pick("dynamic_cover") or cover
    if cover and "300x400" in cover:
        return pick("origin_cover") or cover
    return cover or pick("origin_cover")


def _read_gallery(ref):
    item = _read_item(ref)
    title = web_media.clean_title(item.get("desc")) or f"抖音图文 {ref.post_id}"
    return title, _media_items(item)


def _share_page(ref):
    """Fetch the public share page and return its decoded HTML text."""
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
    except web_media.WebMediaError as error:
        raise GalleryError(PAGE_FAILED) from error
    try:
        web_media.check_request_limit(response)
        if response.status in {401, 403}:
            raise GalleryError(PAGE_ACCESS)
        if response.status in {404, 410}:
            raise GalleryError("抖音作品不存在或已移除，请核对分享链接。")
        if response.status != 200:
            raise GalleryError(PAGE_FAILED)
        content_type = response.headers.get("content-type", "")
        if web_media.declared_type(content_type) not in _HTML_TYPES:
            raise GalleryError(PAGE_FAILED)
        encoding = response.headers.get("content-encoding", "identity")
        if encoding.strip().lower() not in {"", "identity"}:
            raise GalleryError(PAGE_FAILED)
        body = web_media.read_body(response, web_media.HTML_LIMIT)
    finally:
        response.close()
    return web_media.decode_body(body, content_type)


def _router_data(text):
    """Parse ``window._ROUTER_DATA`` without evaluating any page script."""
    match = _ROUTER_DATA.search(text)
    if match is None:
        raise GalleryError(NO_DATA)
    try:
        data, _end = json.JSONDecoder().raw_decode(text, match.end())
    except ValueError as error:
        raise GalleryError(NO_DATA) from error
    if not isinstance(data, dict):
        raise GalleryError(NO_DATA)
    return data


def _post_item(data, post_id):
    """Return the one item whose ``aweme_id`` matches the requested post."""
    result = None
    loader = data.get("loaderData")
    if isinstance(loader, dict):
        for value in loader.values():
            if isinstance(value, dict) and isinstance(value.get("videoInfoRes"), dict):
                result = value["videoInfoRes"]
                break
    if result is None:
        raise GalleryError(NO_DATA)
    items = result.get("item_list")
    item = items[0] if isinstance(items, list) and items else None
    if not isinstance(item, dict):
        if result.get("filter_list"):
            filters = result["filter_list"]
            if isinstance(filters, list) and any(isinstance(row, dict) and
                    row.get("detail_msg") in ("作品已删除", "作品已移除") for row in filters):
                raise GalleryError("抖音作品不存在或已移除，请核对分享链接。")
            raise GalleryError(PAGE_ACCESS)
        raise GalleryError(NO_DATA)
    if str(item.get("aweme_id")) != post_id:
        raise GalleryError(ID_MISMATCH)
    return item


def public_video(canonical_url):
    """Read the declared watermarked MP4. Signed URLs live only in this worker."""
    post_id = canonical_url.rsplit("/", 1)[-1]
    if not re.fullmatch(r"[1-9][0-9]{0,24}", post_id):
        raise GalleryError(INVALID_URL)
    item = _read_item(PostRef(post_id, canonical_url))
    video = item.get("video")
    if not isinstance(video, dict) or item.get("images") or video.get("has_drm"):
        return None

    def addresses(field):
        obj = video.get(field)
        return _addresses(obj.get("url_list")) if isinstance(obj, dict) else []

    def allowed(host):
        return host == "aweme.snssdk.com" or host.endswith(".douyinvod.com")

    failed = False
    for address in dict.fromkeys(addresses("play_addr")[:4]):
        if not address.startswith("https://aweme.snssdk.com/aweme/v1/playwm/?"):
            continue
        try:
            playback = web_media.resolve_public_redirect(
                address, allowed=allowed, message="抖音分享视频暂时不可用，请重新读取。",
                media_type="video/mp4",
            )
        except web_media.RequestLimited:
            raise
        except (OSError, web_media.WebMediaError):
            failed = True
            continue
        author = item.get("author")
        duration = video.get("duration")
        cover = _best_cover(video, addresses)
        return {
            "id": post_id, "webpage_url": canonical_url, "original_url": canonical_url,
            "extractor": "Douyin", "extractor_key": "Douyin",
            "title": web_media.clean_title(item.get("desc")) or f"抖音视频 {post_id}",
            "uploader": web_media.clean_title(author.get("nickname")) if isinstance(author, dict) else "",
            "thumbnail": cover,
            "duration": duration / 1000 if type(duration) is int and duration > 0 else None,
            # Original dimensions do not describe the share rendition.
            "formats": [{"url": playback, "format_id": "share", "ext": "mp4",
                         "vcodec": "unknown", "acodec": "unknown"}],
        }
    if failed:
        raise web_media.WebMediaError("抖音分享视频暂时不可用，请重新读取。")
    return None


def _media_items(item):
    """Build the ordered entry list: image, its live photo, then the music."""
    images = item.get("images")
    if not isinstance(images, list) or not images:
        raise GalleryError(NOT_GALLERY)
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
            # A reply far over the limit is refused as a whole, so stop
            # building entries instead of walking a huge list.
            raise GalleryError(TOO_MANY)
    if not found:
        raise GalleryError(NO_IMAGES)
    music = _music_target(item)
    if music is not None:
        items.append(_entry("audio", 0, "背景音乐", music))
    if len(items) > MAX_ITEMS:
        raise GalleryError(TOO_MANY)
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
    """Pick one address for an image item; its formats never form two items."""
    identity = _identity(image)
    original = image.get("origin_image") or image.get("original_image")
    if isinstance(original, dict):
        for url in _addresses(original.get("url_list")):
            target = _resource(url, identity or _identity(original))
            if target:
                return target
    usable = []
    for url in _addresses(image.get("url_list")):
        target = _resource(url, identity)
        if target is not None:
            usable.append(target)
    if not usable:
        return None
    # The reference implementation prefers a JPEG variant and takes the last
    # one; the other variants stay in the reply and are never downloaded.
    jpeg = [pair for pair in usable if _extension(pair[0]) in {"jpg", "jpeg"}]
    return (jpeg or usable)[-1]


def _live_target(image):
    """Return the live-photo video a declared image carries, if any."""
    video = image.get("video")
    if not isinstance(video, dict):
        return None
    play = video.get("play_addr")
    if not isinstance(play, dict):
        return None
    identity = _identity(play)
    for url in _addresses(play.get("url_list")):
        # The share page's own address is used as declared: a rewritten host
        # path or watermark variant is not something this client may assume.
        target = _resource(url, identity)
        if target is not None:
            return target
    return None


def _music_target(item):
    """Return the background music address declared by the post, if any."""
    music = item.get("music")
    if not isinstance(music, dict):
        return None
    if _silent_music(music):
        return None
    play = music.get("play_url")
    if not isinstance(play, dict):
        return None
    identity = _identity(music)
    for url in _addresses(play.get("url_list")):
        target = _resource(url, identity)
        if target is not None:
            return target
    return None


def _silent_music(music):
    """True only when the reply explicitly declares no audible track.

    A missing or unusable ``duration`` is not evidence of silence, so such a
    resource stays available; an explicit zero (or negative) duration is.
    """
    duration = music.get("duration")
    if isinstance(duration, bool):
        return False
    if isinstance(duration, (int, float)):
        return duration <= 0
    if isinstance(duration, str):
        try:
            return float(duration.strip()) <= 0
        except ValueError:
            return False
    return False


def _addresses(value):
    """Return the string addresses of a declared ``url_list``, nothing else."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def _identity(obj):
    """Return a stable object identity string when the reply declares one."""
    uri = obj.get("uri")
    if not isinstance(uri, str) or not uri or len(uri) > 512:
        return None
    for char in uri:
        if unicodedata.category(char) in {"Cc", "Cf", "Cs", "Co", "Cn"}:
            return None
    try:
        uri.encode("utf-8")
    except UnicodeEncodeError:
        return None
    return uri


def _resource(url, identity=None):
    """Validate one resource address; return ``(url, digest)`` or ``None``.

    Only HTTPS on the default port on a known media domain is accepted, with
    no user information or malformed port.  The digest covers the declared
    identity, or else the canonical authority plus path, never the temporary
    query, so a re-read of the same post yields the same selection.  A generic
    path whose file is decided by the query has no stable identity and is not
    offered at all.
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
    if not _resource_host(host):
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


def _extension(url):
    return posixpath.splitext(unquote(urlsplit(url).path))[1].lower().lstrip(".")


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
