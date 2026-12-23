"""Public collection metadata only. Never execute page scripts or invent episode URLs from ordinals."""
import json
import re
from html.parser import HTMLParser
from urllib.parse import unquote, urlsplit

from . import douyin_gallery as gallery, web_media

PATH = re.compile(r"/(?:share/)?(mix|collection|playlet/detail|series)/([1-9][0-9]{5,23})/?")
ID = re.compile(r"[1-9][0-9]{5,23}")
MAX_EPISODES = 1000


def reference(url):
    if not isinstance(url, str):
        return None
    try:
        p = urlsplit(url)
        if (p.scheme != "https" or p.hostname not in gallery.PAGE_DOMAINS or
                p.username is not None or p.port not in (None,443) or p.netloc.endswith(":")):
            return None
    except ValueError:
        return None
    m = PATH.fullmatch(p.path)
    if not m:
        return None
    return ("短剧" if m[1] in {"series", "playlet/detail"} else "合集",
            m[2], f"https://{p.hostname}{p.path}")


class DataScripts(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = False
        self.blocks = []

    def handle_starttag(self, tag, attrs):
        if tag == "script":
            self.active = dict(attrs).get("id") in {"RENDER_DATA", "__NEXT_DATA__"}

    def handle_data(self, value):
        if self.active:
            try:
                self.blocks.append(json.loads(unquote(value) if value.lstrip().startswith("%") else value))
            except (ValueError, RecursionError):
                pass

    def handle_endtag(self, tag):
        if tag == "script":
            self.active = False


def clean_rows(rows):
    if not isinstance(rows, list) or len(rows) > MAX_EPISODES:
        return []
    result, seen = [], set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        vid = row.get("id")
        if not isinstance(vid, str) or not ID.fullmatch(vid) or vid in seen:
            continue
        seen.add(vid)
        i = len(result)+1
        title = web_media.clean_title(row.get("title")) or f"第 {i} 项"
        result.append(dict(index=i, title=title, url=f"https://www.douyin.com/video/{vid}"))
    return result


def _value(obj, *keys):
    return next((obj[k] for k in keys if obj.get(k) is not None), None)


def parse(html, ref):
    kind, identity, _ = ref
    keys = ("mix_id","mixId") if kind == "合集" else ("series_id","seriesId","playlet_id")
    scripts = DataScripts()
    scripts.feed(html)
    try:
        scripts.blocks.append(gallery._router_data(html))
    except (gallery.GalleryError, RecursionError):
        pass
    stack = list(scripts.blocks)
    best = None
    for _ in range(50000):
        if not stack:
            break
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
            continue
        if not isinstance(node, dict):
            continue
        stack.extend(v for v in node.values() if isinstance(v, (dict,list)))
        meta = _value(node, "mixInfo","mix_info") if kind == "合集" else _value(node,"seriesInfo","series_info")
        if not isinstance(meta, dict):
            meta = node
        ids = {str(obj[k]) for obj in (node, meta) for k in keys if obj.get(k) is not None}
        if ids != {identity}:
            continue
        raw = _value(node,"aweme_list","awemeList","item_list","itemList","episode_list","episodeList","episodes")
        if not isinstance(raw, list):
            continue
        if len(raw) > MAX_EPISODES:
            raise gallery.GalleryError("列表超过 1000 项，请分批粘贴作品链接。")
        rows, seen = [], set()
        for item in raw:
            if not isinstance(item, dict) or any(str(item[k]) != identity for k in keys if k in item):
                continue
            if any(item.get(k) for k in ("is_private","is_delete","is_locked","isLocked","need_pay","needPay")):
                continue
            vid = str(_value(item, "aweme_id","awemeId","item_id","itemId"))
            if not ID.fullmatch(vid) or vid in seen:
                continue
            seen.add(vid)
            title = web_media.clean_title(_value(item,"desc","title","episode_name","episodeName"))
            number = _value(item, "episode_no","episodeNo","episode_number","episodeNumber")
            if type(number) is int and number > 0:
                title = f"第 {number} 集 {title}".strip()
            rows.append(dict(id=vid, title=title))
        if rows and (not best or len(rows)>len(best[1])):
            title = web_media.clean_title(_value(meta,"mix_name","mixName","series_name","seriesName","title"))
            best = (title or f"抖音{kind}", rows)
    if not best:
        raise gallery.GalleryError("页面没有可核对的公开分集列表，请粘贴具体作品链接。")
    return best


def inspect(url):
    ref = reference(url)
    if not ref:
        raise gallery.GalleryError("请使用抖音合集或短剧详情页链接。")
    _, response = web_media.open_public(ref[2], allow_query=False, accept="text/html",
        page=True, allowed=gallery.PAGE_DOMAINS.__contains__, message=gallery.PAGE_FAILED)
    try:
        web_media.check_request_limit(response)
        mime = response.headers.get("content-type","")
        if (response.status != 200 or web_media.declared_type(mime) not in web_media.HTML_TYPES
                or response.headers.get("content-encoding","identity").lower() != "identity"):
            raise gallery.GalleryError(gallery.PAGE_FAILED)
        html = web_media.decode_body(web_media.read_body(response,web_media.HTML_LIMIT),mime)
    finally:
        response.close()
    return parse(html,ref)
