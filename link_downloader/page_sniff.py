"""Static HTML media-URL sniffer using the shared public-only transport.

Extracts public ``.m3u8`` / ``.mp4`` / ``.webm`` / ``.flv`` candidates from
``<video>``/``<source>`` tags, DPlayer ``data-config`` attributes and JSON
player configs without executing scripts or launching a headless browser.
"""

from __future__ import annotations

import html as html_lib
import json
import re
from urllib.parse import urljoin, urlsplit

from . import web_media

_VIDEO_TAG_RE = re.compile(r"<(?:video|source)\b[^>]*?\bsrc\s*=\s*['\"]([^'\"]+)['\"]", re.I)
_DATA_CONFIG_RE = re.compile(r"\bdata-config\s*=\s*['\"]([^'\"]+)['\"]", re.I)
_MEDIA_URL_RE = re.compile(
    r"https?(?:://|:\\/\\/|\s*:\\u002[fF]\\u002[fF]|:\\u002[fF]\\u002[fF])[A-Za-z0-9._~:/?#\[\]@!$'()*+,;=%\\\-]+\.(?:m3u8|mp4|webm|flv)(?:\?(?:(?!&quot;)[A-Za-z0-9._~:/?#\[\]@!$&'()*+,;=%\\\-])*)?",
    re.I,
)
_EXT_RANK = {".m3u8": 0, ".mp4": 1, ".webm": 2, ".flv": 3}
_SKIP_PARTS = ("/ad/", "/ads/", "preview", "trailer", "thumb", "poster")


def _clean_candidate(raw: str, base_url: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        return ""
    text = html_lib.unescape(raw.strip())
    text = text.replace("\\/", "/").replace("\\u002f", "/").replace("\\u002F", "/")
    text = text.replace("\\u0026", "&").replace("\\u003d", "=")
    text = text.rstrip("\"'\\")
    url = urljoin(base_url, text)
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return ""
    if parts.scheme.lower() not in {"http", "https"} or not host:
        return ""
    if parts.username is not None or parts.password is not None:
        return ""
    return url


def _ext_of(url: str) -> str:
    path = urlsplit(url).path.lower()
    for ext in _EXT_RANK:
        if path.endswith(ext):
            return ext
    return ""


def _walk_json_urls(obj, found: list[str], depth: int = 0) -> None:
    if depth > 6:
        return
    if isinstance(obj, dict):
        for key, value in obj.items():
            if isinstance(value, str) and str(key).lower() in {"url", "src", "playurl", "play_url", "video"}:
                found.append(value)
            else:
                _walk_json_urls(value, found, depth + 1)
    elif isinstance(obj, list):
        for item in obj[:50]:
            _walk_json_urls(item, found, depth + 1)


def find_in_html(text: str, base_url: str) -> list[dict]:
    """Return deduplicated public media candidates ordered by stream usefulness."""
    raw_urls: list[str] = []
    if not isinstance(text, str) or not text:
        return []
    raw_urls.extend(_VIDEO_TAG_RE.findall(text))
    for blob in _DATA_CONFIG_RE.findall(text):
        try:
            data = json.loads(html_lib.unescape(blob))
        except ValueError:
            continue
        _walk_json_urls(data, raw_urls)
    raw_urls.extend(_MEDIA_URL_RE.findall(text))

    seen: set[str] = set()
    items: list[dict] = []
    for raw in raw_urls:
        url = _clean_candidate(raw, base_url)
        if not url or url in seen:
            continue
        ext = _ext_of(url)
        if not ext:
            continue
        seen.add(url)
        low_path = urlsplit(url).path.lower()
        secondary = any(token in low_path for token in _SKIP_PARTS)
        items.append({"url": url, "ext": ext, "secondary": secondary})
    items.sort(key=lambda item: (item["secondary"], _EXT_RANK.get(item["ext"], 9)))
    return items


def sniff_static(url: str) -> list[dict]:
    """Fetch one public HTML page through ``web_media`` and extract media URLs."""
    try:
        parts = urlsplit(str(url).strip())
        origin_host = (parts.hostname or "").lower()
    except ValueError:
        return []
    if not origin_host:
        return []
    _final, response = web_media.open_public(
        url,
        allow_query=True,
        accept="text/html,application/xhtml+xml",
        page=True,
        allowed=lambda host: host == origin_host,
        message="无法读取网页内容。",
    )
    try:
        if response.status != 200:
            return []
        ctype = response.headers.get("content-type", "")
        if web_media.declared_type(ctype) not in ("text/html", "application/xhtml+xml"):
            return []
        body = web_media.read_body(response, web_media.HTML_LIMIT)
    finally:
        response.close()
    return find_in_html(web_media.decode_body(body, ctype), url)
