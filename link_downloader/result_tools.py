"""Result actions. Never use a URL from an error string as a navigation target."""
import re
from dataclasses import replace
from urllib.parse import urlsplit

from .link_input import MEGA_KEY, mega_typed_key


def recovery(candidate, message):
    if candidate.source != "video":
        if candidate.source == "mega" and "密钥" in message:
            return "code", "填写解密密钥并重试"
        if candidate.source in {"quark", "baidu", "pan123"} and any(
                key in message for key in ("需要提取码", "提取码不正确", "缺少提取码", "访问码错误")):
            return "code", "补填提取码并重试"
        if any(k in message for k in ("分享已取消", "分享已过期", "分享已失效")):
            return "edit", "检查或更换分享链接"
        if "登录" in message or "引擎" in message:
            return "pan", "前往网盘页处理"
        return "", ""
    if "登录" in message or "HTTP 401" in message:
        try:
            host = (urlsplit(candidate.url).hostname or "").lower().rstrip(".")
        except ValueError:
            return "", ""
        for domain, action, label in (("bilibili.com", "bili", "登录 B 站"),
                                      ("b23.tv", "bili", "登录 B 站"),
                                      ("youtube.com", "youtube", "管理 YouTube 会话"),
                                      ("youtu.be", "youtube", "管理 YouTube 会话")):
            if host == domain or host.endswith("." + domain):
                return action, label
    if any(k in message for k in ("暂不支持", "链接无效", "HTTP 404", "HTTP 410")):
        return "edit", "检查或更换链接"
    if any(k in message for k in ("HTTP 412", "HTTP 429", "请求过于频繁")):
        return "wait", "站点暂时拒绝请求，请稍后再试"
    if any(k in message for k in ("网络", "超时", "连接站点失败")):
        return "network", "请检查网络连接后重试"
    return "", ""


def corrected_candidate(candidate, text):
    if candidate.source == "mega":
        value = mega_typed_key(text)
        if not MEGA_KEY.fullmatch(value):
            raise ValueError("请填写分享链接 # 后的解密密钥。")
    elif candidate.source in {"quark", "baidu", "pan123"}:
        value = text.strip()
        if not re.fullmatch(r"[A-Za-z0-9]{1,32}", value):
            raise ValueError("请只填写提取码中的字母和数字。")
    else:
        raise ValueError("该链接不支持提取码。")
    return replace(candidate, password=value)


def extra_details(info):
    # Never pass raw extractor dictionaries or signed URLs through the UI channel.
    def clean(value, limit):
        if not isinstance(value, str):
            return ""
        text = " ".join(value[:2048].split())
        if re.search(r"(?i)://|www\.|[?&]\w+=|(?:cookie|token|authorization|密码|提取码)\s*[:：=]", text):
            return ""
        return text[:limit]

    tags = info.get("tags")
    tags = [clean(t, 32) for t in tags[:12]] if isinstance(tags, list) else []
    codec = clean(info.get("vcodec"), 48)
    rate = info.get("tbr")
    return dict(description=clean(info.get("description"), 500),
                tags="、".join(t for t in tags if t),
                codec=codec if codec != "none" else "",
                bitrate=f"{rate:g} kb/s" if type(rate) in (int, float) and 0 < rate < 1e9 else "")


def detail_text(item, duration, size):
    fields = (("标题", item.title), ("平台", item.platform), ("作者", item.author),
              ("发布", item.published), ("时长", duration), ("选择画质", item.quality),
              ("大小", size), ("解析参考编码", item.codec), ("解析参考码率", item.bitrate),
              ("标签", item.tags), ("简介", item.description))
    return "\n".join(f"{key}　{value}" for key, value in fields if value)
