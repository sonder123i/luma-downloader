"""Pinned pan-engine ``detect`` reply builder for test doubles (isolated copy).

Test doubles in this repository used to answer only ``openShare`` /
``addShareTasks`` because the old controller skipped ``detect``; after the
workbench routes every share through ``detect`` first, the same doubles answer
a real ``detect`` request with the echo shape observed from the pinned engine.
No network, account or user data is involved.
"""
from __future__ import annotations

from urllib.parse import urlsplit

PROVIDER_NAMES = {
    "baidu": "百度网盘",
    "quark": "夸克网盘",
    "pan123": "123云盘",
    "mega": "Mega",
    "pikpak": "PikPak",
    "torrent": "BT 种子",
}


def _empty(text: str) -> dict:
    return {"shares": [], "direct": [], "unknown": [text] if text else []}


def detect(text: str) -> dict:
    text = str(text or "").strip()
    if text.startswith("magnet:"):
        tail = text.split("btih:", 1)[-1].split("&", 1)[0]
        return {
            "shares": [{
                "provider": "torrent", "providerName": PROVIDER_NAMES["torrent"],
                "url": text, "id": tail[:40], "pwd": "",
                "extra": {"kind": "magnet"},
            }],
            "direct": [], "unknown": [],
        }
    try:
        parts = urlsplit(text)
        host = (parts.hostname or "").lower()
    except ValueError:
        return _empty(text)
    if host == "mega.nz":
        segments = [s for s in parts.path.split("/") if s]
        if len(segments) >= 2 and segments[0] in ("file", "folder"):
            kind, handle = segments[0], segments[1]
            sub = segments[3] if len(segments) >= 4 and segments[2] in ("file", "folder") else ""
            return {
                "shares": [{
                    "provider": "mega", "providerName": PROVIDER_NAMES["mega"],
                    "url": text, "id": handle, "pwd": "",
                    "extra": {"key": "", "kind": kind, "sub": sub},
                }],
                "direct": [], "unknown": [],
            }
        return _empty(text)
    if host == "pan.baidu.com" and "/s/" in parts.path:
        share_id = parts.path.rsplit("/s/", 1)[-1].strip("/")
        provider = "baidu"
    elif host == "pan.quark.cn" and "/s/" in parts.path:
        share_id = parts.path.rsplit("/s/", 1)[-1].strip("/")
        provider = "quark"
    elif host in ("www.123pan.com", "123pan.com", "www.123pan.cn", "123pan.cn"):
        share_id = parts.path.rsplit("/s/", 1)[-1].strip("/")
        provider = "pan123"
    elif host in ("mypikpak.com", "www.mypikpak.com") and "/s/" in parts.path:
        share_id = parts.path.rsplit("/s/", 1)[-1].strip("/")
        provider = "pikpak"
    else:
        return _empty(text)
    if not share_id:
        return _empty(text)
    return {
        "shares": [{
            "provider": provider, "providerName": PROVIDER_NAMES[provider],
            "url": text, "id": share_id, "pwd": "",
        }],
        "direct": [], "unknown": [],
    }
