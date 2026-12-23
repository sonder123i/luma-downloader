"""Metadata only. Never serialize cookies, raw info, user profiles or media URLs."""
import json
import re
from urllib.parse import urlsplit, parse_qs
from pathlib import Path
from . import bilibili
from .output_plan import stem

LIMIT = 100


class CommentError(Exception):
    pass


def supported(url):
    try:
        if not isinstance(url, str):
            return False
        if bilibili.video_ref(url):
            return True
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.username is not None or parts.port not in (None,443):
            return False
        if parts.hostname == "youtu.be":
            video = parts.path[1:].rstrip("/")
        elif parts.hostname in ("www.youtube.com", "youtube.com", "m.youtube.com"):
            if parts.path.rstrip("/") == "/watch":
                ids = parse_qs(parts.query, keep_blank_values=True).get("v", [])
                video = ids[0] if len(ids) == 1 else ""
            elif parts.path.startswith("/shorts/"):
                video = parts.path[8:].rstrip("/")
            else:
                return False
        else:
            return False
        return bool(re.fullmatch(r"[A-Za-z0-9_-]{11}", video))
    except (ValueError, bilibili.PartError):
        return False


def export(info, stage, warning=False):
    if not isinstance(info, dict) or info.get("is_live") or info.get("_type") in ("playlist","multi_video"):
        raise CommentError("请选择单条非直播视频导出评论。")
    rows = []
    try:
        for item in info.get("comments") or ():
            if not isinstance(item, dict) or not isinstance(item.get("text"), str) or not item["text"].strip():
                continue
            row = {k: item[k][:16384] for k in ("text","author","id","parent") if isinstance(item.get(k), str)}
            row.update({k: item[k] for k in ("timestamp","like_count") if type(item.get(k)) is int})
            rows.append(row)
            if len(rows) >= LIMIT:
                break
    except Exception:
        warning = True
    if not rows:
        raise CommentError("未获取到公开评论，可能已关闭评论或加载中断，请稍后重试。")
    title = str(info.get("title") or "视频")[:500]
    data = dict(title=title, count=len(rows), limit=LIMIT, comments=rows,
                notice="加载有异常，仅保留已获取的评论。" if warning else "公开评论样本，可能不完整。")
    name = stem(title, directory=stage) + f" 评论样本 {len(rows)}条" + ("（加载异常）" if warning else "") + ".json"
    with (Path(stage)/name).open("x", encoding="utf-8", errors="replace") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
    return name
