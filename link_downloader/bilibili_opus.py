"""Parse public Bilibili dynamic/article (opus/cv) image and live-photo posts.

Uses the shared public-only transport in :mod:`web_media` so every outbound
request stays within the exact Bilibili host allow-list and SSRF boundary.
No login cookie or script execution is used.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from . import web_media
from .platform_errors import PlatformError

PAGE_HOSTS = frozenset({"bilibili.com", "www.bilibili.com", "m.bilibili.com", "t.bilibili.com"})
API_HOSTS = frozenset({"api.bilibili.com"})
HTML_TYPES = ("text/html", "application/xhtml+xml")
JSON_TYPES = ("application/json", "text/plain")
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
MEDIA_HOSTS_EXACT = frozenset({
    "i0.hdslb.com", "i1.hdslb.com", "i2.hdslb.com", "i3.hdslb.com",
})
MEDIA_SUFFIXES = (".hdslb.com", ".bilivideo.com")
_HOST_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\Z")
_OPUS_PATH = re.compile(r"/(?:opus|dynamic)/([0-9]{1,24})/?\Z")
_T_PATH = re.compile(r"/([0-9]{1,24})/?\Z")
_CV_PATH = re.compile(r"/read/(?:cv|mobile/)([0-9]{1,24})/?\Z")
_INITIAL_STATE = re.compile(r"window\.__INITIAL_STATE__\s*=\s*")
_SELECTION = re.compile(r"(image|live)\.(?:0|[1-9][0-9]{0,3})\.[0-9a-f]{16}\Z")
_FRAGMENT = "media="

# Bilibili's edge risk-control (Dejavu) answers a non-browser User-Agent with a
# captcha shell instead of the post HTML or API JSON.  This is the same public
# browser UA the mobile gallery path uses; it carries no cookie or identity.
BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

INVALID_URL = "B 站图文仅支持公开的动态或专栏链接。"
PAGE_FAILED = "无法读取 B 站图文页面，请稍后重试。"
NO_MEDIA = "这条 B 站动态或专栏里没有找到可下载的图片。"
INVALID_SELECTION = "媒体选择无效。"
TOO_MANY = "这条 B 站动态或专栏的图片超过 50 项，无法识别。"
ID_MISMATCH = "图文信息与链接不一致，请重新识别。"
SELECTION_CHANGED = "选中的媒体已不存在或已变化，请重新识别作品。"
RESOURCE_BLOCKED = "该媒体地址不允许下载。"
MEDIA_FAILED = "媒体下载失败，请重试。"
MEDIA_TYPE = "该地址不是可下载的图片或视频。"
MEDIA_TOO_LARGE = "媒体文件超过 256 MiB，无法下载。"
MEDIA_EMPTY = "媒体文件为空，无法下载。"


class BilibiliOpusError(PlatformError):
    """Displayable fixed error for Bilibili opus/article lookups."""


class GalleryError(BilibiliOpusError):
    """Gallery selection/download errors use the shared fixed-message shape."""


class OpusInspection(tuple):
    """``(title, entries)`` tuple with author/raw-image details attached."""

    def __new__(cls, title, entries, *, author="", canonical_url="", images=()):
        value = super().__new__(cls, (title, entries))
        value.author = author
        value.canonical_url = canonical_url
        value.images = tuple(images)
        return value


@dataclass(frozen=True)
class OpusRef:
    post_id: str
    kind: str  # "opus" | "cv"
    canonical_url: str


def opus_ref(url: str) -> OpusRef | None:
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").lower()
        port = parts.port
    except (ValueError, UnicodeError):
        return None
    if parts.scheme.lower() not in {"http", "https"} or host not in PAGE_HOSTS:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if port is not None and port != (443 if parts.scheme.lower() == "https" else 80):
        return None
    if host == "t.bilibili.com":
        m = _T_PATH.fullmatch(parts.path or "")
        if m:
            pid = m.group(1)
            return OpusRef(pid, "opus", f"https://www.bilibili.com/opus/{pid}")
        return None
    m = _OPUS_PATH.fullmatch(parts.path or "")
    if m:
        pid = m.group(1)
        return OpusRef(pid, "opus", f"https://www.bilibili.com/opus/{pid}")
    m = _CV_PATH.fullmatch(parts.path or "")
    if m:
        cv = m.group(1)
        return OpusRef(f"cv{cv}", "cv", f"https://www.bilibili.com/read/cv{cv}/")
    return None


def gallery_ref(url):
    """Gallery contract entry point: same reference as :func:`opus_ref`."""
    return opus_ref(url)


def _normalize_src(raw: object) -> str:
    if not isinstance(raw, str) or not raw.strip():
        return ""
    src = raw.strip()
    if src.startswith("//"):
        src = "https:" + src
    elif src.startswith("http://"):
        src = "https://" + src[7:]
    if not src.startswith("https://"):
        return ""
    return src.split("@", 1)[0]


def _dimension(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value > 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        number = int(value.strip())
        return number if number > 0 else None
    return None


def _append_pics(pics: object, raw: list[dict]) -> None:
    if not isinstance(pics, list):
        return
    for item in pics:
        if isinstance(item, dict):
            raw.append(
                {
                    "url": item.get("url") or item.get("src"),
                    "live_url": item.get("live_url") or item.get("live_src"),
                    "width": item.get("width"),
                    "height": item.get("height"),
                }
            )


def _raw_pics(detail: dict) -> list[dict]:
    """Collect declared pictures from both real page/API response shapes."""
    raw: list[dict] = []
    modules = detail.get("modules")
    if isinstance(modules, list):
        for mod in modules:
            if not isinstance(mod, dict):
                continue
            content = mod.get("module_content")
            if isinstance(content, dict):
                for para in content.get("paragraphs") or []:
                    if not isinstance(para, dict):
                        continue
                    pic = para.get("pic")
                    if isinstance(pic, dict):
                        _append_pics(pic.get("pics"), raw)
                _append_pics(content.get("pics"), raw)
            top = mod.get("module_top")
            if isinstance(top, dict):
                display = top.get("display")
                if isinstance(display, dict):
                    album = display.get("album")
                    if isinstance(album, dict):
                        _append_pics(album.get("pics"), raw)
                    opus = display.get("opus")
                    if isinstance(opus, dict):
                        _append_pics(opus.get("pics"), raw)
    elif isinstance(modules, dict):
        dynamic = modules.get("module_dynamic")
        if isinstance(dynamic, dict):
            major = dynamic.get("major")
            if isinstance(major, dict):
                draw = major.get("draw")
                if isinstance(draw, dict):
                    _append_pics(draw.get("items"), raw)
                opus = major.get("opus")
                if isinstance(opus, dict):
                    _append_pics(opus.get("pics"), raw)
                    _append_pics(opus.get("images"), raw)
                article = major.get("article")
                if isinstance(article, dict):
                    _append_pics(article.get("pics"), raw)
    return raw


def extract_images(detail: dict) -> list[dict]:
    """Extract deduplicated original images and optional live-photo URLs."""
    if not isinstance(detail, dict):
        return []
    pics = _raw_pics(detail)
    out: list[dict] = []
    seen: set[str] = set()
    for pic in pics:
        src = _normalize_src(pic.get("url"))
        if not src or src in seen:
            continue
        seen.add(src)
        entry = {
            "url": src,
            "thumb": src + "@480w.webp",
            "width": _dimension(pic.get("width")),
            "height": _dimension(pic.get("height")),
        }
        live = _normalize_src(pic.get("live_url"))
        if live:
            entry["live_url"] = live
        out.append(entry)
    return out


def _detail_title(detail: dict) -> str:
    title = ""
    modules = detail.get("modules")
    if isinstance(modules, list):
        for mod in modules:
            mt = mod.get("module_title") if isinstance(mod, dict) else None
            if isinstance(mt, dict) and isinstance(mt.get("text"), str) and mt["text"].strip():
                title = mt["text"].strip()
                break
    basic = detail.get("basic")
    if not title and isinstance(basic, dict) and isinstance(basic.get("title"), str):
        title = re.sub(r"\s*-\s*哔哩哔哩\s*$", "", basic["title"]).strip()
    if not title and isinstance(modules, dict):
        dynamic = modules.get("module_dynamic")
        desc = dynamic.get("desc") if isinstance(dynamic, dict) else None
        if isinstance(desc, dict) and isinstance(desc.get("text"), str):
            title = desc["text"].strip()
    return web_media.clean_title(title)


def _detail_author(detail: dict) -> str:
    modules = detail.get("modules")
    author = None
    if isinstance(modules, list):
        for mod in modules:
            if isinstance(mod, dict) and isinstance(mod.get("module_author"), dict):
                author = mod["module_author"]
                break
    elif isinstance(modules, dict):
        author = modules.get("module_author")
    if isinstance(author, dict) and isinstance(author.get("name"), str):
        return web_media.clean_title(author["name"])
    return ""


def _parse_state(html: str, post_id: str) -> tuple[str, str, list[dict]]:
    match = _INITIAL_STATE.search(html or "")
    if not match:
        # Risk-control/captcha shells and app-only pages have no state object.
        raise BilibiliOpusError(PAGE_FAILED)
    try:
        state, _ = json.JSONDecoder().raw_decode(html, match.end())
    except (ValueError, RecursionError) as error:
        raise BilibiliOpusError(PAGE_FAILED) from error
    detail = state.get("detail") if isinstance(state, dict) else None
    if not isinstance(detail, dict):
        raise BilibiliOpusError(NO_MEDIA)
    images = extract_images(detail)
    if not images:
        raise BilibiliOpusError(NO_MEDIA)
    title = _detail_title(detail) or f"B站图文 {post_id}"
    return title, _detail_author(detail), images


def parse_opus_html(html: str, post_id: str) -> tuple[str, list[dict]]:
    title, _author, images = _parse_state(html, post_id)
    return title, images


def _fetch_page(ref: OpusRef) -> tuple[str, str, list[dict]]:
    try:
        _final, response = web_media.open_public(
            ref.canonical_url,
            allow_query=False,
            accept="text/html,application/xhtml+xml",
            page=True,
            allowed=lambda host: host in PAGE_HOSTS,
            message=PAGE_FAILED,
            user_agent=BROWSER_UA,
        )
    except web_media.WebMediaError as error:
        raise BilibiliOpusError(PAGE_FAILED) from error
    try:
        web_media.check_request_limit(response)
        if response.status != 200:
            raise BilibiliOpusError(PAGE_FAILED)
        ctype = response.headers.get("content-type", "")
        if web_media.declared_type(ctype) not in HTML_TYPES:
            raise BilibiliOpusError(PAGE_FAILED)
        encoding = response.headers.get("content-encoding", "identity").strip().lower()
        if encoding not in {"", "identity"}:
            raise BilibiliOpusError(PAGE_FAILED)
        body = web_media.read_body(response, web_media.HTML_LIMIT)
    finally:
        response.close()
    return _parse_state(web_media.decode_body(body, ctype), ref.post_id)


def _fetch_api(ref: OpusRef, path: str) -> tuple[str, str, list[dict]]:
    url = f"https://api.bilibili.com/x/polymer/web-dynamic/v1/{path}?id={ref.post_id}"
    try:
        _final, response = web_media.open_public(
            url,
            allow_query=True,
            accept="application/json,text/plain",
            page=False,
            allowed=lambda host: host in API_HOSTS,
            message=PAGE_FAILED,
            user_agent=BROWSER_UA,
        )
    except web_media.WebMediaError as error:
        raise BilibiliOpusError(PAGE_FAILED) from error
    try:
        web_media.check_request_limit(response)
        if response.status != 200:
            raise BilibiliOpusError(PAGE_FAILED)
        ctype = response.headers.get("content-type", "")
        if web_media.declared_type(ctype) not in JSON_TYPES:
            raise BilibiliOpusError(PAGE_FAILED)
        encoding = response.headers.get("content-encoding", "identity").strip().lower()
        if encoding not in {"", "identity"}:
            raise BilibiliOpusError(PAGE_FAILED)
        body = web_media.read_body(response, web_media.HTML_LIMIT)
    finally:
        response.close()
    try:
        payload = json.loads(web_media.decode_body(body, ctype))
    except (ValueError, RecursionError) as error:
        raise BilibiliOpusError(PAGE_FAILED) from error
    if not isinstance(payload, dict) or payload.get("code") != 0:
        raise BilibiliOpusError(PAGE_FAILED)
    data = payload.get("data")
    item = data.get("item") if isinstance(data, dict) else None
    if not isinstance(item, dict):
        raise BilibiliOpusError(PAGE_FAILED)
    declared = item.get("id_str")
    if declared is not None and str(declared) != ref.post_id:
        raise BilibiliOpusError(ID_MISMATCH)
    images = extract_images(item)
    if not images:
        raise BilibiliOpusError(NO_MEDIA)
    title = _detail_title(item) or f"B站图文 {ref.post_id}"
    return title, _detail_author(item), images


def _load_opus(ref: OpusRef) -> tuple[str, str, list[dict]]:
    """Read the post HTML, falling back to the public JSON API when blocked."""
    try:
        return _fetch_page(ref)
    except BilibiliOpusError as error:
        if str(error) == NO_MEDIA:
            raise
        page_error = error
    if ref.kind == "opus":
        last = page_error
        for path in ("opus/detail", "detail"):
            try:
                return _fetch_api(ref, path)
            except BilibiliOpusError as error:
                last = error
        raise last
    raise page_error


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def _entry(kind: str, position: int, title: str, url: str) -> dict:
    return {
        "kind": kind,
        "index": 0,
        "title": title,
        "selection": f"{kind}.{position}.{_digest(url)}",
        "url": url,
    }


def _media_items(images: list[dict]) -> list[dict]:
    """Build ordered internal rows: each image, then its declared live photo."""
    items: list[dict] = []
    ordinal = 0
    for image in images:
        url = image.get("url")
        if not isinstance(url, str) or not url:
            continue
        ordinal += 1
        items.append(_entry("image", ordinal, f"图片 {ordinal}", url))
        live = image.get("live_url")
        if isinstance(live, str) and live:
            items.append(_entry("live", ordinal, f"实况 {ordinal}", live))
        if len(items) > MAX_ITEMS:
            raise GalleryError(TOO_MANY)
    if not items:
        raise GalleryError(NO_MEDIA)
    for index, item in enumerate(items, start=1):
        item["index"] = index
    return items


def _public_entries(items: list[dict]) -> list[dict]:
    return [
        {
            "index": item["index"],
            "title": item["title"],
            "media_kind": item["kind"],
            "selection": item["selection"],
        }
        for item in items
    ]


def inspect_opus(url: str) -> OpusInspection:
    """Return ``(title, gallery_entries)`` plus author/raw-image attributes."""
    ref = opus_ref(url)
    if ref is None:
        raise BilibiliOpusError(INVALID_URL)
    title, author, images = _load_opus(ref)
    items = _media_items(images)
    return OpusInspection(
        title,
        _public_entries(items),
        author=author,
        canonical_url=ref.canonical_url,
        images=images,
    )


def inspect_gallery(post_url: str) -> tuple[str, list[dict]]:
    """Gallery contract entry point returning ``(title, public_entries)``."""
    inspection = inspect_opus(post_url)
    return inspection[0], inspection[1]


def _read_gallery(ref: OpusRef) -> tuple[str, list[dict]]:
    title, _author, images = _load_opus(ref)
    return title, _media_items(images)


def is_selection(value) -> bool:
    """True for a well-formed, URL-free media selection."""
    return isinstance(value, str) and _SELECTION.fullmatch(value) is not None


def selection_url(post_url, selection):
    """Return the canonical post address plus the internal ``#media=`` choice."""
    ref = opus_ref(post_url)
    if ref is None:
        raise GalleryError(INVALID_URL)
    if not is_selection(selection):
        raise GalleryError(INVALID_SELECTION)
    return f"{ref.canonical_url}#{_FRAGMENT}{selection}"


def _selection_request(url):
    ref = opus_ref(url)
    if ref is None:
        raise GalleryError(INVALID_URL)
    fragment = urlsplit(url).fragment
    if not fragment.startswith(_FRAGMENT):
        raise GalleryError(INVALID_SELECTION)
    selection = fragment[len(_FRAGMENT):]
    if not is_selection(selection):
        raise GalleryError(INVALID_SELECTION)
    return ref, selection


def _resource_host(host):
    if host in MEDIA_HOSTS_EXACT:
        return True
    if not any(host.endswith(suffix) for suffix in MEDIA_SUFFIXES):
        return False
    if host.endswith("..hdslb.com") or host.endswith("..bilivideo.com"):
        return False
    return all(_HOST_LABEL.fullmatch(label) for label in host.split("."))


def download_media(internal_url, stage, progress=None, *, pacer=None):
    """Download the one media item named by an internal ``#media=`` address."""
    ref, selection = _selection_request(internal_url)
    title, items = _read_gallery(ref)
    item = next((entry for entry in items if entry["selection"] == selection), None)
    if item is None:
        raise GalleryError(SELECTION_CHANGED)
    return _download(item, title, Path(stage), progress,
                     **({"pacer": pacer} if pacer is not None else {}))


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


def _filename(item, title, content_type):
    kind = item["kind"]
    position = int(item["selection"].split(".")[1])
    stem = web_media.safe_stem(title, "B站图文")
    marker = f"{KIND_LABELS[kind]}{position}"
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
