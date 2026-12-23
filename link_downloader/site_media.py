"""One explicitly selected HTML video. Only the canonical post may be stored."""
import re

from . import channels, domestic_short_links as links, kuaishou_gallery, web_media

HELPER = channels.HELPER.with_name("LumaSites.exe")
NAMES = {"douyin": "抖音", "xiaohongshu": "小红书", "kuaishou": "快手"}
CDNS = {"douyin": ("douyinvod.com",), "xiaohongshu": ("xhscdn.com",),
        "kuaishou": ("yximgs.com", "kwai.net", "kwaicdn.com")}
EXPIRED = "网页视频地址不可用，请单独重试并重新选择当前作品。"


def identify(url):
    """Return a platform and non-secret post locator. Short links have no ID yet."""
    if not isinstance(url, str) or not url.startswith("https://") or len(url) > 8192:
        return "", ""
    short = links.short_ref(url)
    if short and short.platform in NAMES:
        return short.platform, ""
    video = links.douyin_video_url(url)
    if video:
        return "douyin", video
    for site in ("kuaishou", "xiaohongshu"):
        try:
            return site, links.resolve_url(site, url).canonical_url
        except web_media.WebMediaError:
            pass
    return "", ""


def clean(url, data):
    site, expected = identify(url)
    if not site or not isinstance(data, dict):
        return None
    origin, page = identify(data.get("page"))
    if origin != site or not page or (expected and page != expected):
        return None
    media = data.get("url")
    if not channels._url(media, CDNS[site]):
        return None
    duration = data.get("seconds")
    if type(duration) not in (float, int) or not 0 < duration <= 86400:
        return None
    title = web_media.clean_title(data.get("title"))
    if re.search(r"https?://|(?:token|signature|vkey|cookie)=", title, re.I):
        title = ""
    return dict(page=page, url=media, seconds=duration,
                title=title or NAMES[site] + "视频 " + page.rsplit("/", 1)[1])


def video_info(page, payload):
    data = clean(page, payload)
    if not data or page != data["page"]:
        raise web_media.WebMediaError(EXPIRED)
    site, _ = identify(page)
    return _mp4(site, page, data["url"], data["title"], data["seconds"])


def _mp4(site, page, url, title, seconds):
    domains = CDNS[site]
    if not channels._url(url, domains):
        raise web_media.WebMediaError(EXPIRED)
    final, response = web_media.open_public(
        url, allow_query=True, accept="video/mp4,application/octet-stream",
        page=False, allowed=lambda host: channels._allowed(host, domains), message=EXPIRED)
    try:
        web_media.check_request_limit(response)
        if response.status != 200 or not channels._url(final.url, domains):
            raise web_media.WebMediaError(EXPIRED)
        head = bytearray()
        for chunk in response.body_chunks(limit=63):
            head.extend(chunk)
            if len(head) >= 8:
                break
        if head[4:8] != b"ftyp":
            raise web_media.WebMediaError(EXPIRED)
        size = response.content_length
    finally:
        response.close()
    return dict(id=page.rsplit("/", 1)[1], extractor=NAMES[site], extractor_key=site,
                original_url=page, webpage_url=page, title=title, duration=seconds,
                formats=[dict(url=final.url, format_id="web", ext="mp4",
                              filesize=size, vcodec="unknown", acodec="unknown")])


def note_source(page, note):
    """Accept only a same-note, declared MP4. Never carry page parameters over."""
    if (identify(page)[0] != "xiaohongshu" or not isinstance(note, dict)
            or note.get("type") != "video"):
        return None
    video = note.get("video")
    if not isinstance(video, dict) or video.get("has_drm") or video.get("drm"):
        return None
    media = video.get("media")
    streams = media.get("stream") if isinstance(media, dict) else None
    if not isinstance(streams, dict):
        return None
    for codec in ("h264", "h265", "av1"):
        rows = streams.get(codec)
        if not isinstance(rows, list):
            continue
        for row in rows[:10]:
            if not isinstance(row, dict) or row.get("drm") or row.get("has_drm"):
                continue
            ms = row.get("duration")
            if type(ms) not in (float, int) or not 0 < ms <= 86400000:
                continue
            backups = row.get("backupUrls")
            for url in [row.get("masterUrl")] + (backups[:3] if isinstance(backups, list) else []):
                data = clean(page, dict(page=page, url=url, seconds=ms / 1000,
                                        title=note.get("title") or note.get("desc")))
                if data:
                    return data


def kuaishou_video(ref):
    """Use only declared same-post public video candidates, never atlas items."""
    ks = kuaishou_gallery
    photo = ks._post_photo(ks._share_page(ref), ref.post_id)
    if ks._copy_kind(photo)[0] != "video" or any(photo.get(k) for k in ("drm", "has_drm", "isDrm")):
        return None
    title = web_media.clean_title(photo.get("caption")) or "快手视频 " + ref.post_id
    duration = photo.get("duration")
    seconds = duration / 1000 if type(duration) is int and 0 < duration <= 86400000 else None
    for url in (ks._main_mv_url(photo), photo.get("photoUrl"), ks._manifest_url(photo)):
        try:
            info = _mp4("kuaishou", ref.canonical_url, url, title, seconds)
        except web_media.RequestLimited:
            raise
        except (OSError, web_media.WebMediaError):
            continue
        if channels._url(photo.get("coverUrl"), CDNS["kuaishou"]):
            info["thumbnail"] = photo["coverUrl"]
        return info
