"""Resolve official Chinese short share links before gallery inspection.

Douyin, Kuaishou and Xiaohongshu app "copy link" actions normally return a
short address.  This module recognises only the official short-link hosts,
resolves them with the shared bounded public transport, and converts the final
address to the already validated canonical gallery or video address.  It never
reads cookies, follows arbitrary hosts or forwards share query parameters into
the result; Xiaohongshu's explicitly accepted ``xsec_token`` context stays a
separate, memory-only value.

The module has no Qt dependency and performs no request until :func:`resolve`
is called for an address accepted by :func:`short_ref`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlsplit

from . import douyin_gallery, kuaishou_gallery, web_media, xiaohongshu_gallery

SHORT_HOSTS = {
    "douyin": frozenset({"v.douyin.com"}),
    "kuaishou": frozenset({"v.kuaishou.com"}),
    "xiaohongshu": frozenset({
        "xhslink.com", "www.xhslink.com", "xhslink.cn", "www.xhslink.cn",
    }),
}
ALLOWED_HOSTS = {
    "douyin": frozenset({
        "v.douyin.com", "douyin.com", "www.douyin.com", "m.douyin.com",
        "iesdouyin.com", "www.iesdouyin.com",
    }),
    "kuaishou": frozenset({
        "v.kuaishou.com", "kuaishou.com", "www.kuaishou.com",
        "m.gifshow.com", "c.kuaishou.com", "v.m.kuaishou.com",
        "v.m.chenzhongtech.com",
    }),
    "xiaohongshu": frozenset({
        "xhslink.com", "www.xhslink.com", "xhslink.cn", "www.xhslink.cn",
        "xiaohongshu.com", "www.xiaohongshu.com", "m.xiaohongshu.com",
    }),
}
MAX_REDIRECTS = 6
SHORT_PATH = re.compile(r"/[A-Za-z0-9_-]{1,64}(?:/[A-Za-z0-9_-]{1,64})?/?\Z")
DOUYIN_VIDEO = re.compile(r"/(?:share/)?video/([1-9][0-9]{0,24})/?\Z")
DOUYIN_HOSTS = frozenset({
    "douyin.com", "www.douyin.com", "m.douyin.com", "www.iesdouyin.com",
})
KUAISHOU_PHOTO = re.compile(r"/(?:short-video|fw/photo)/([A-Za-z0-9_-]{1,128})/?\Z")
XHS_NOTE = re.compile(r"/(?:explore|discovery/item)/([0-9a-f]{24})/?\Z")
XHS_HOSTS = frozenset({"xiaohongshu.com", "www.xiaohongshu.com", "m.xiaohongshu.com"})

RESOLVE_FAILED = "短链接没有跳转到可识别的作品页面，请重新复制分享链接后重试。"
RESOLVE_BLOCKED = "短链接跳转到了不受支持的地址，已停止识别。"


@dataclass(frozen=True)
class ShortRef:
    """One recognised official short link and its platform."""

    platform: str
    url: str


@dataclass(frozen=True)
class Resolved:
    """Canonical identity after a bounded redirect check.

    ``context_url`` is only present for an explicitly accepted Xiaohongshu
    share context.  It must stay in memory and is never written to history or a
    queue record.
    """

    platform: str
    final_url: str = field(repr=False)
    canonical_url: str
    media_type: str
    context_url: str | None = field(default=None, repr=False)

    def identity(self):
        return dict(site=self.platform, canonicalUrl=self.canonical_url,
                    canonicalId=self.canonical_url.rstrip("/").rsplit("/", 1)[-1],
                    mediaType=self.media_type)


def _parts(url):
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url.strip())
        host = parts.hostname
        port = parts.port
    except (ValueError, UnicodeError):
        return None
    if parts.scheme.lower() not in {"http", "https"} or not host:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    if parts.netloc.rsplit("@", 1)[-1].endswith(":"):
        return None
    if port is not None and port != (443 if parts.scheme.lower() == "https" else 80):
        return None
    return parts, host.lower()


def short_ref(url):
    """Return a normalised short reference, or ``None`` for every other URL.

    Query and fragment are deliberately dropped: a short-link code is carried
    by its path only.  The returned address is always HTTPS with the exact
    official short-link host, default port, no user information and a bounded
    ASCII path.
    """
    parsed = _parts(url)
    if parsed is None:
        return None
    parts, host = parsed
    platform = next(
        (name for name, hosts in SHORT_HOSTS.items() if host in hosts), None
    )
    if platform is None or SHORT_PATH.fullmatch(parts.path or "/") is None:
        return None
    return ShortRef(platform, f"https://{host}{parts.path}")


def _host_in(platform):
    hosts = ALLOWED_HOSTS[platform]

    def allowed(host):
        return host in hosts

    return allowed


def douyin_video_url(url):
    parsed = _parts(url)
    if parsed is None:
        return None
    parts, host = parsed
    if parts.scheme.lower() != "https" or host not in DOUYIN_HOSTS:
        return None
    match = DOUYIN_VIDEO.fullmatch(parts.path or "/")
    if match is None:
        # Some shared video links open the discovery page with modal_id set.
        if parts.path.rstrip("/") != "/discover":
            return None
        values = parse_qs(parts.query).get("modal_id", [])
        if len(values) != 1 or not re.fullmatch(r"[1-9][0-9]{0,24}", values[0]):
            return None
        ident = values[0]
    else:
        ident = match.group(1)
    return f"https://www.douyin.com/video/{ident}"


def resolve_url(platform, final_url):
    """Turn a validated final URL into a canonical identity without requesting."""
    if platform == "douyin":
        from . import douyin_series
        series = douyin_series.reference(final_url)
        if series:
            return Resolved(platform, final_url, series[2], "series")
        ref = douyin_gallery.gallery_ref(final_url)
        if ref is not None:
            return Resolved(platform, final_url, ref.canonical_url, "gallery")
        video = douyin_video_url(final_url)
        if video is not None:
            return Resolved(platform, final_url, video, "video")
        raise web_media.WebMediaError(RESOLVE_FAILED)
    if platform == "kuaishou":
        ref = kuaishou_gallery.gallery_ref(final_url)
        parsed = _parts(final_url)
        if ref is None and parsed is not None:
            parts, host = parsed
            if parts.scheme.lower() == "https" and host in ALLOWED_HOSTS["kuaishou"]:
                match = KUAISHOU_PHOTO.fullmatch(parts.path or "")
                if match is not None:
                    return Resolved(
                        platform, final_url,
                        f"https://www.kuaishou.com/short-video/{match.group(1)}",
                        "gallery",
                    )
        if ref is None:
            raise web_media.WebMediaError(RESOLVE_FAILED)
        return Resolved(platform, final_url, ref.canonical_url, "gallery")
    if platform == "xiaohongshu":
        ref = xiaohongshu_gallery.gallery_ref(final_url)
        context = xiaohongshu_gallery.share_context(final_url) if ref else None
        if ref is None:
            parsed = _parts(final_url)
            if parsed is not None:
                parts, host = parsed
                match = XHS_NOTE.fullmatch(parts.path or "")
                if (parts.scheme.lower() == "https" and host in XHS_HOSTS
                        and match is not None):
                    canonical = (
                        f"https://www.xiaohongshu.com/explore/{match.group(1)}"
                    )
                    normalised = canonical + (f"?{parts.query}" if parts.query else "")
                    return Resolved(
                        platform, final_url, canonical, "gallery",
                        xiaohongshu_gallery.share_context(normalised),
                    )
                if (parts.scheme.lower() == "https" and host in XHS_HOSTS
                        and (parts.path or "").startswith(("/login", "/website-login"))):
                    raise web_media.WebMediaError(xiaohongshu_gallery.LOGIN_REQUIRED)
            raise web_media.WebMediaError(RESOLVE_FAILED)
        return Resolved(platform, final_url, ref.canonical_url, "gallery", context)
    raise web_media.WebMediaError(RESOLVE_FAILED)


def _is_xhs_note_url(url):
    try:
        resolve_url("xiaohongshu", url)
        return True
    except web_media.WebMediaError:
        return False


def resolve(url):
    """Resolve one official short link with explicit per-platform host rules."""
    ref = url if isinstance(url, ShortRef) else short_ref(url)
    if ref is None:
        raise web_media.WebMediaError(RESOLVE_FAILED)
    extra = {"stop_when": _is_xhs_note_url} if ref.platform == "xiaohongshu" else {}
    final_url = web_media.resolve_public_redirect(
        ref.url,
        allowed=_host_in(ref.platform),
        message=RESOLVE_BLOCKED,
        max_hops=MAX_REDIRECTS,
        **extra,
    )
    try:
        return resolve_url(ref.platform, final_url)
    except web_media.WebMediaError:
        raise
    except (ValueError, UnicodeError) as error:
        raise web_media.WebMediaError(RESOLVE_FAILED) from error
