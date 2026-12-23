"""One-share authorization boundary. Only the public locator is persistent."""
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import re

from . import web_media

HELPER = Path(__file__).resolve().parents[1] / ".tools" / "channels" / "LumaChannels.exe"
UNAVAILABLE = "视频号播放地址不可用或已过期，请重新授权解析。"
LOGIN = "请单独重试这条视频号任务，在独立窗口中重新授权。"
MEDIA = ("finder.video.qq.com", "finder.video.wechat.com", "mpvideo.qpic.cn")
COVERS = ("qpic.cn", "qlogo.cn", "finder.video.qq.com")


def code(url):
    value = web_media.channels_share_id(url)
    if value:
        return value
    if not web_media.channels_page(url):
        return None
    p = urlsplit(url)
    if p.path.rstrip("/") != "/finder-preview/pages/sph":
        return None
    ids = parse_qs(p.query, keep_blank_values=True).get("id", [])
    if len(ids) == 1 and re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", ids[0]):
        return ids[0]


def locator(value):
    return f"https://weixin.qq.com/sph/{value}"


def _allowed(host, domains):
    return any(host == domain or host.endswith("." + domain) for domain in domains)


def _url(url, domains):
    if (not isinstance(url, str) or len(url) > 8192 or not url.isascii()
            or re.search(r"[\x00-\x20\\#\x7f]", url)):
        return False
    try:
        p = urlsplit(url)
        return bool(p.scheme == "https" and p.hostname and p.path not in ("", "/")
                    and p.netloc.lower() in (p.hostname, p.hostname + ":443")
                    and _allowed(p.hostname, domains))
    except ValueError:
        return False


def clean(page, payload):
    key = code(page)
    if (not key or not isinstance(payload, dict) or payload.get("code") != key
            or not isinstance(payload.get("urls"), list)):
        return None
    urls = [u for u in payload["urls"][:3] if _url(u, MEDIA)]
    if not urls:
        return None
    def label(s):
        text = web_media.clean_title(s)
        return "" if re.search(r"https?://|(?:token|signature|vkey)=", text, re.I) else text
    cover = payload.get("cover")
    return dict(code=key, urls=urls, cover=cover if _url(cover, COVERS) else "",
                author=label(payload.get("author")), title=label(payload.get("title")) or "视频号作品")


def video_info(page, payload):
    data = clean(page, payload)
    if not data:
        raise web_media.WebMediaError(LOGIN)
    for url in dict.fromkeys(data["urls"]):
        try:
            final, response = web_media.open_public(
                url, allow_query=True, accept="video/mp4,application/octet-stream",
                page=False, allowed=lambda h: _allowed(h, MEDIA), message=UNAVAILABLE)
            try:
                web_media.check_request_limit(response)
                if response.status != 200 or not _url(final.url, MEDIA):
                    continue
                head = bytearray()
                for chunk in response.body_chunks(limit=63):
                    head.extend(chunk)
                    if len(head) >= 8:
                        break
                if head[4:8] != b"ftyp":
                    continue
                size = response.content_length
            finally:
                response.close()
        except web_media.RequestLimited:
            raise
        except (OSError, web_media.WebMediaError):
            continue
        return dict(id=data["code"], extractor="微信视频号", extractor_key="Channels",
                    original_url=page, webpage_url=page, title=data["title"],
                    uploader=data["author"], thumbnail=data["cover"] or None,
                    formats=[dict(url=final.url, format_id="share", ext="mp4",
                                  filesize=size, vcodec="unknown", acodec="unknown")])
    raise web_media.WebMediaError(UNAVAILABLE)
