"""Expand public mobile shares before dispatch, without forwarding cookies."""
import re
from urllib.parse import parse_qs, urljoin, urlsplit
from . import (bilibili, bilibili_collection, bilibili_favorites, bilibili_opus,
               bilibili_space, domestic_short_links, youtube_playlist, web_media)

SHORT = {"b23.tv": "B站", "bili2233.cn": "B站", "v.douyin.com": "抖音",
         "xhslink.com": "小红书", "www.xhslink.com": "小红书",
         "xhslink.cn": "小红书", "www.xhslink.cn": "小红书",
         "v.kuaishou.com": "快手"}
SITES = {"B站": "bilibili", "抖音": "douyin", "小红书": "xiaohongshu", "快手": "kuaishou"}
ERROR = "分享链接未能安全展开，请复制作品详情页的完整链接。"


def parts(url):
    if not isinstance(url, str) or len(url)>4096 or re.search(r"[\x00-\x20\\\x7f]", url):
        return None
    try:
        p = urlsplit(url)
        if p.scheme == "https" and p.hostname and p.netloc.lower() in {p.hostname, p.hostname+":443"}:
            return p
    except ValueError:
        pass
    return None


def platform(url):
    p = parts(url)
    if not p or not re.fullmatch(r"/(?:[a-zA-Z0-9_-]{1,16}/)?[a-zA-Z0-9_-]{1,128}/?", p.path):
        return None
    return SHORT.get(p.hostname)


def destination(site, url):
    p = parts(url)
    if not p:
        return None
    if site == "B站":
        try:
            video = bilibili.video_ref(url)
            if video:
                base = "https://www.bilibili.com/video/" + video.vid
                return base if video.page is None else video.canonical_url()
            for reader in (bilibili_opus.opus_ref, bilibili_collection.collection_ref,
                           bilibili_favorites.favorites_ref, bilibili_space.space_ref):
                ref = reader(url)
                if ref:
                    return ref.canonical_url
        except (bilibili.PartError, ValueError):
            return None
    elif key := SITES.get(site):
        try:
            resolved = domestic_short_links.resolve_url(key, url)
            return resolved.context_url or resolved.canonical_url
        except web_media.WebMediaError:
            pass
    return None


def identity(url):
    """Only public components, never a raw redirect, signature or session.

    Never raises for an unusable Bilibili part parameter: callers use this as a
    cheap identity probe (including from Qt slots), so a bad ``p`` degrades to
    an ``invalid`` media type instead of an exception.  The explicit part-error
    flow is still produced later by the worker/extractor.
    """
    p = parts(url)
    if not p:
        return {}
    try:
        if site := platform(url):
            key = SITES[site]
            return dict(site=key, mediaType="short", part=bilibili.requested_page(p.query) if key == "bilibili" else None)
        video = bilibili.video_ref(url)
    except bilibili.PartError:
        return {"mediaType": "invalid"}
    if video:
        return dict(site="bilibili", canonicalId=video.vid, canonicalUrl=video.canonical_url(),
                    part=video.page or 1, mediaType="video")
    if p.hostname in {"space.bilibili.com", "bilibili.com", "www.bilibili.com", "m.bilibili.com",
                      "t.bilibili.com"}:
        if page := destination("B站", url):
            media_type = "gallery" if bilibili_opus.opus_ref(url) is not None else "collection"
            return dict(site="bilibili", canonicalUrl=page, canonicalId=page.partition("://")[2],
                        mediaType=media_type)
    if p.hostname in {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be"}:
        if playlist := youtube_playlist.playlist_ref(url):
            page = playlist.canonical_url
            return dict(site="youtube", canonicalUrl=page, canonicalId=page.partition("://")[2], mediaType="collection")
        ids = parse_qs(p.query, keep_blank_values=True).get("v", [])
        vid = p.path[1:] if p.hostname == "youtu.be" else (
            ids[0] if p.path.rstrip("/") == "/watch" and len(ids) == 1 else "")
        if re.fullmatch(r"[A-Za-z0-9_-]{11}", vid):
            return dict(site="youtube", canonicalUrl=youtube_playlist.video_url(vid),
                        canonicalId=vid, mediaType="video")
    for key, hosts in domestic_short_links.ALLOWED_HOSTS.items():
        if p.hostname in hosts:
            try:
                return domestic_short_links.resolve_url(key, url).identity()
            except web_media.WebMediaError:
                return {}
    return {}


def checked_bili_target(original, expanded):
    """Revalidate the worker reply at the UI boundary, including explicit P."""
    try:
        requested = bilibili.requested_page(urlsplit(original).query)
        page = destination("B站", expanded)
        if requested:
            ref = bilibili.video_ref(page)
            return ref.canonical_url(requested) if ref and ref.page in (None, requested) else None
        return page
    except ValueError:
        return None


def expand(url):
    site = platform(url)
    seen = set()
    requested = None
    for _ in range(4):
        if not site or platform(url) != site or url in seen:
            break
        seen.add(url)
        if site == "B站":
            try:
                page = bilibili.requested_page(urlsplit(url).query)
            except bilibili.PartError:
                raise web_media.WebMediaError(ERROR) from None
            if page and requested and page != requested:
                break
            requested = page or requested
        target = web_media._parse_target(url, allow_query=True, message=ERROR)
        response = web_media._request(target, accept="text/html,application/xhtml+xml")
        try:
            location = response.headers.get("location", "")
            web_media.check_request_limit(response)
            if response.status == 200 and requested:
                break
            if response.status == 200:
                return ""  # HTML landing page, let the original extractor handle it
            if response.status not in (301,302,303,307,308) or not location:
                break
            if re.search(r"[\x00-\x20\\\x7f]", location):
                break
            try:
                url = urljoin(url, location)
            except ValueError:
                break
        finally:
            response.close()
        final = destination(site, url)
        if final:
            if requested:
                ref = bilibili.video_ref(final)
                if not ref or ref.page not in (None, requested):
                    break
                return bilibili.canonical_part_url(ref.vid, requested)
            return final
    raise web_media.WebMediaError(ERROR)
