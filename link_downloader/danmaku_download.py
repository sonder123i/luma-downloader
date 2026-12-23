"""Download one Bilibili part's native danmaku XML, and nothing else.

The part is identified by a direct public BV/av address and resolved against
the same bounded view-JSON reader the parts UI uses.  Only the page the caller
asked for is accepted: there is no default-cid fallback and no video stream,
playlist, login session or extractor engine involved.  The XML resource is
then fetched through the shared public transport in
:mod:`link_downloader.web_media` from one exact, fixed host and path.

Only the resulting safe filename leaves this module.  Response text, XML
content and any session information are never included in an error or a log.
"""

from __future__ import annotations

import codecs
import os
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from uuid import uuid4

from . import bilibili, web_media

DANMAKU_LIMIT = 8 * 1024 * 1024
HOST = "comment.bilibili.com"

NO_BILIBILI = "仅弹幕仅支持 B 站公开视频的单条链接。"
VIEW_FAILED = "无法读取视频信息，请重新解析链接后重试。"
ID_MISMATCH = "视频信息不匹配，请重新解析链接后重试。"
NO_PAGE = "没有找到请求的分 P，请重新打开链接。"
NO_CID = "这个分 P 没有可用的弹幕地址。"
INVALID_CID = "弹幕编号无效，无法下载。"
INVALID_URL = "弹幕地址无效或跳转异常，无法下载。"
STATUS_FAILED = "弹幕服务器返回异常，无法下载。"
TYPE_FAILED = "弹幕内容格式不支持，无法下载。"
TOO_LARGE = "弹幕文件超过 8 MiB，无法下载。"
ENCODING_FAILED = "弹幕内容编码无效，不是 UTF-8 文本，无法保存。"
EMPTY = "弹幕文件为空，无法下载。"
NO_DANMAKU = "这个视频没有可下载的弹幕。"
BAD_STRUCTURE = "弹幕内容格式无效，不是有效的弹幕 XML。"
DOWNLOAD_FAILED = "弹幕下载失败，请重试。"
SAVE_FAILED = "弹幕保存失败，请检查保存目录和可用空间。"

_XML_TYPES = frozenset({"application/xml", "text/xml"})
_HEADER_TAGS = frozenset({"chatserver", "chatid", "mission", "maxlimit", "state",
                          "real_name", "source"})
_PATH = re.compile(r"/([1-9][0-9]*)\.xml\Z")
_DTD = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_ATTR = re.compile(r"[\x21-\x7e]+\Z")
_BV = re.compile(r"BV[0-9A-Za-z]+\Z")


def _positive(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def xml_url(cid):
    """Return the one fixed resource address for a validated page CID."""
    if not _positive(cid):
        raise web_media.WebMediaError(INVALID_CID)
    return f"https://{HOST}/{cid}.xml"


def resolve_page(url, view=None):
    """Return ``(page, cid, title)`` for one exact direct BV/av part.

    ``view`` may reuse one already-read trusted response; otherwise the
    existing bounded public view reader is called once.  A requested part is
    matched by its number only, exactly once.  The video's root cid is never
    consulted.
    """
    try:
        ref = bilibili.video_ref(url)
    except bilibili.PartError as error:
        raise web_media.WebMediaError(str(error)) from error
    if ref is None:
        raise web_media.WebMediaError(NO_BILIBILI)
    payload = bilibili.fetch_view(ref) if view is None else view
    if not isinstance(payload, dict) or payload.get("code") != 0:
        raise web_media.WebMediaError(VIEW_FAILED)
    data = payload.get("data")
    if not isinstance(data, dict):
        raise web_media.WebMediaError(VIEW_FAILED)

    if ref.kind == "bv":
        bvid = data.get("bvid")
        if not isinstance(bvid, str) or bvid != ref.vid:
            raise web_media.WebMediaError(ID_MISMATCH)
    else:
        aid = data.get("aid")
        if isinstance(aid, bool) or not isinstance(aid, (int, str)) or str(aid) != ref.vid[2:]:
            raise web_media.WebMediaError(ID_MISMATCH)
        bvid = data.get("bvid")
        if bvid is not None and (not isinstance(bvid, str) or not _BV.fullmatch(bvid)):
            raise web_media.WebMediaError(ID_MISMATCH)

    pages = data.get("pages")
    if not isinstance(pages, list) or not pages:
        raise web_media.WebMediaError(NO_PAGE)
    target = ref.page if ref.page is not None else 1
    matches = [raw for raw in pages
               if isinstance(raw, dict) and raw.get("page") == target
               and _positive(raw.get("page"))]
    if len(matches) != 1:
        raise web_media.WebMediaError(NO_PAGE)
    cid = matches[0].get("cid")
    if not _positive(cid):
        raise web_media.WebMediaError(NO_CID)
    name = data.get("title")
    title = name.strip() if isinstance(name, str) else ""
    return target, cid, title or "未命名视频"


def _target_allowed(target, cid):
    """Every request, including a redirect hop, must be this one XML address."""
    if (target is None or target.host != HOST or target.scheme != "https"
            or target.port != 443):
        return False
    match = _PATH.fullmatch(target.path or "")
    return match is not None and int(match.group(1)) == cid


def _same_resource(final, cid):
    """Refuse a final response that is no longer the requested resource."""
    if not _target_allowed(final, cid):
        raise web_media.WebMediaError(INVALID_URL)


def _decode(body):
    if body.startswith(codecs.BOM_UTF8):
        body = body[len(codecs.BOM_UTF8):]
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError as error:
        raise web_media.WebMediaError(ENCODING_FAILED) from error


def _valid_structure(text, cid):
    """Only the known B 站 shape: header fields then plain, attributed ``<d>``.

    Returns ``False`` for a well-formed file that simply has no danmaku yet.
    A ``chatid`` header, when present, must name this exact part's CID.
    """
    if _DTD.search(text):
        raise web_media.WebMediaError(BAD_STRUCTURE)
    try:
        root = ET.fromstring(text)
    except ET.ParseError as error:
        raise web_media.WebMediaError(BAD_STRUCTURE) from error
    if root.tag != "i":
        raise web_media.WebMediaError(BAD_STRUCTURE)
    for child in root:
        if child.tag == "chatid":
            value = (child.text or "").strip()
            if not value.isascii() or not value.isdecimal() or int(value) != cid:
                raise web_media.WebMediaError(BAD_STRUCTURE)
        elif child.tag in _HEADER_TAGS:
            if len(child):
                raise web_media.WebMediaError(BAD_STRUCTURE)
        elif child.tag == "d":
            if len(child):
                raise web_media.WebMediaError(BAD_STRUCTURE)
            attributes = child.get("p")
            if (not isinstance(attributes, str) or not _ATTR.fullmatch(attributes)
                    or attributes.count(",") > 16):
                raise web_media.WebMediaError(BAD_STRUCTURE)
        else:
            raise web_media.WebMediaError(BAD_STRUCTURE)
    return any(child.tag == "d" for child in root)

def _free_name(stage, filename):
    if not (stage / filename).exists():
        return filename
    stem, extension = os.path.splitext(filename)
    for number in range(2, 1000):
        candidate = f"{stem} ({number}){extension}"
        if not (stage / candidate).exists():
            return candidate
    raise web_media.WebMediaError(SAVE_FAILED)


def _discard(path):
    if path is None:
        return
    try:
        Path(path).unlink()
    except OSError:
        pass


def download_danmaku(cid, page, stage, *, title="", progress=None):
    """Save the exact raw XML bytes of one part into ``stage`` and name it."""
    url = xml_url(cid)
    if not _positive(page):
        raise web_media.WebMediaError(NO_PAGE)
    if progress is not None:
        progress("正在下载弹幕…", 0)
    final, response = web_media.open_public(
        url,
        allow_query=False,
        accept="application/xml,text/xml",
        page=False,
        allowed=lambda host: host == HOST,
        message=INVALID_URL,
        target_allowed=lambda target: _target_allowed(target, cid),
    )
    part = None
    try:
        if response.status != 200:
            raise web_media.WebMediaError(STATUS_FAILED)
        encoding = response.headers.get("content-encoding", "identity").strip().lower()
        if encoding not in {"", "identity"}:
            raise web_media.WebMediaError(TYPE_FAILED)
        declared = web_media.declared_type(response.headers.get("content-type", ""))
        if declared not in _XML_TYPES:
            raise web_media.WebMediaError(TYPE_FAILED)
        _same_resource(final, cid)
        length = response.content_length
        if length is not None and length > DANMAKU_LIMIT:
            raise web_media.WebMediaError(TOO_LARGE)
        try:
            body = web_media.read_body(response, DANMAKU_LIMIT)
        except web_media.WebMediaError as error:
            if str(error) == web_media.PAGE_TOO_LARGE:
                raise web_media.WebMediaError(TOO_LARGE) from error
            if str(error) == web_media.PAGE_FAILED:
                raise web_media.WebMediaError(DOWNLOAD_FAILED) from error
            raise
        if not body:
            raise web_media.WebMediaError(EMPTY)
        if length is not None and len(body) < length:
            raise web_media.WebMediaError(DOWNLOAD_FAILED)
        has_danmaku = _valid_structure(_decode(body), cid)
        if not has_danmaku:
            raise web_media.WebMediaError(NO_DANMAKU)
        if progress is not None:
            progress("正在保存弹幕…", None)
        stem = web_media.safe_stem(title if isinstance(title, str) else "", "弹幕")
        filename = _free_name(
            Path(stage), f"{stem} · P{page}（弹幕）.xml"
        )
        part = Path(stage) / f".danmaku-{uuid4().hex}.part"
        part.write_bytes(body)
        part.replace(Path(stage) / filename)
        return filename
    except OSError:
        _discard(part)
        raise web_media.WebMediaError(SAVE_FAILED) from None
    except BaseException:
        _discard(part)
        raise
    finally:
        response.close()
