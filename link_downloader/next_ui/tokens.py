"""Design tokens, WCAG contrast math, and source palette definitions."""

from __future__ import annotations

import colorsys
from typing import Any

FONT_FAMILIES = (
    "Microsoft YaHei UI",
    "Microsoft YaHei",
    "Segoe UI Variable",
    "Segoe UI",
    "Noto Sans SC",
    "DengXian",
    "Noto Sans CJK SC",
    "sans-serif",
)

SOURCE_LABELS: dict[str, str] = {
    "video": "视频",
    "baidu": "百度网盘",
    "quark": "夸克网盘",
    "pan123": "123云盘",
    "mega": "Mega",
    "torrent": "BT",
    "telegram": "Telegram",
    "pikpak": "PikPak",
    "invalid": "无效",
}

HISTORY_SOURCE_LABELS: dict[str, str] = {
    "video": "视频",
    "baidu": "百度网盘",
    "quark": "夸克网盘",
    "pan123": "123云盘",
    "mega": "Mega",
}

QUEUE_STATUS_LABELS: dict[str, str] = {
    "skipped": "同名已跳过",
    "queued": "等待中",
    "running": "下载中",
    "paused": "已暂停",
    "completed": "已完成",
    "failed": "失败",
    "cancelled": "已取消",
    "cancelling": "正在取消",
}

OPERATION_LABELS: dict[str, str] = {
    "download": "视频",
    "download_audio": "音频",
    "download_original_audio": "原音轨",
    "download_cover": "封面",
    "download_subtitle": "字幕",
    "download_danmaku": "弹幕",
    "download_comments": "评论",
    "record_live": "直播",
    "download_clip": "片段",
    "download_web_media": "网页媒体",
    "download_douyin_media": "抖音媒体",
    "download_kuaishou_media": "快手媒体",
    "download_x_media": "X 媒体",
    "download_instagram_media": "Instagram 媒体",
    "download_xiaohongshu_media": "小红书媒体",
    "download_bilibili_media": "B 站图文",
}

SOURCE_ACCENTS: dict[str, str] = {
    "src-video": "#38BDF8",
    "src-bilibili": "#FF7AA8",
    "src-youtube": "#FF6B6B",
    "src-baidu": "#6EA8FF",
    "src-quark": "#B79CFF",
    "src-pan123": "#5ED3E8",
    "src-mega": "#FF8A7A",
    "src-torrent": "#F59E0B",
    "src-telegram": "#38AECC",
    "src-pikpak": "#8B7CFF",
}

SOURCE_TO_ACCENT_ROLE: dict[str, str] = {
    "video": "src-video",
    "baidu": "src-baidu",
    "quark": "src-quark",
    "pan123": "src-pan123",
    "mega": "src-mega",
    "torrent": "src-torrent",
    "telegram": "src-telegram",
    "pikpak": "src-pikpak",
    "invalid": "src-video",
}

THEME_TOKENS: dict[str, dict[str, str]] = {
    "night": {
        "stageBg0": "#0B1020",
        "stageBg1": "#10172A",
        "stageBg2": "#161E34",
        "textPrimary": "#F5F7FA",
        "textSecondary": "#C4CCDC",
        "textMuted": "#8C98B2",
        "glassBase": "#14FFFFFF",
        "matteTop": "#F0141A2C",
        "matteBottom": "#F00D1320",
        "matteFlat": "#E0121826",
        "rimStart": "#52FFFFFF",
        "rimEnd": "#14FFFFFF",
        "matteTopRim": "#47FFFFFF",
        "matteBottomEdge": "#59000000",
        "focusRing": "#7CC4FF",
        "stateError": "#F87171",
        "stateVerified": "#34D399",
        "stateWarning": "#FBBF24",
    },
    "day": {
        "stageBg0": "#F3F6FC",
        "stageBg1": "#FFFFFF",
        "stageBg2": "#E9EEF7",
        "textPrimary": "#141926",
        "textSecondary": "#3E4A61",
        "textMuted": "#5E6B84",
        "glassBase": "#CCFFFFFF",
        "matteTop": "#F5FFFFFF",
        "matteBottom": "#F5EEF3FB",
        "matteFlat": "#FAFFFFFF",
        "rimStart": "#FFFFFFFF",
        "rimEnd": "#D6DFEE",
        "matteTopRim": "#FFFFFFFF",
        "matteBottomEdge": "#26141926",
        "focusRing": "#2563EB",
        "stateError": "#DC2626",
        "stateVerified": "#059669",
        "stateWarning": "#D97706",
    },
    "contrast": {
        "stageBg0": "#000000",
        "stageBg1": "#0A0A0A",
        "stageBg2": "#141414",
        "textPrimary": "#FFFFFF",
        "textSecondary": "#E2E8F0",
        "textMuted": "#CBD5E1",
        "glassBase": "#FF0A0A0A",
        "matteTop": "#FF0A0A0A",
        "matteBottom": "#FF0A0A0A",
        "matteFlat": "#FF0A0A0A",
        "rimStart": "#FFFFFFFF",
        "rimEnd": "#FF94A3B8",
        "matteTopRim": "#FFFFFFFF",
        "matteBottomEdge": "#FF94A3B8",
        "focusRing": "#FFD60A",
        "stateError": "#FF6B6B",
        "stateVerified": "#4ADE80",
        "stateWarning": "#FFD60A",
    },
}

DEFAULT_AMBIENT_PALETTE: dict[str, Any] = {
    "dominant": "#1D2A44",
    "secondary": "#10172A",
    "accent": "#7CC4FF",
    "onAccent": "#04101F",
    "surfaceTint": "#141C2E",
    "scrim": "#070A12",
    "source": "fallback",
    "contrastPassed": True,
    "coverKey": "",
}


def hex_to_rgb01(color: str) -> tuple[float, float, float]:
    c = color.strip().lstrip("#")
    if len(c) == 8:
        c = c[2:]
    if len(c) != 6:
        return (0.04, 0.06, 0.12)
    r = int(c[0:2], 16) / 255.0
    g = int(c[2:4], 16) / 255.0
    b = int(c[4:6], 16) / 255.0
    return (r, g, b)


def rgb01_to_hex(rgb: tuple[float, float, float]) -> str:
    r = max(0, min(255, round(rgb[0] * 255)))
    g = max(0, min(255, round(rgb[1] * 255)))
    b = max(0, min(255, round(rgb[2] * 255)))
    return f"#{r:02x}{g:02x}{b:02x}"


def _linearize_channel(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def relative_luminance(hex_color: str) -> float:
    r, g, b = hex_to_rgb01(hex_color)
    return (
        0.2126 * _linearize_channel(r)
        + 0.7152 * _linearize_channel(g)
        + 0.0722 * _linearize_channel(b)
    )


def contrast_ratio(fg_hex: str, bg_hex: str) -> float:
    l1 = relative_luminance(fg_hex)
    l2 = relative_luminance(bg_hex)
    lighter = max(l1, l2)
    darker = min(l1, l2)
    return (lighter + 0.05) / (darker + 0.05)


def blend_srgb(fg_hex: str, fg_alpha: float, bg_hex: str) -> str:
    fr, fg, fb = hex_to_rgb01(fg_hex)
    br, bg, bb = hex_to_rgb01(bg_hex)
    a = max(0.0, min(1.0, fg_alpha))
    return rgb01_to_hex(
        (
            fr * a + br * (1.0 - a),
            fg * a + bg * (1.0 - a),
            fb * a + bb * (1.0 - a),
        )
    )


def clamp_background_color(hex_color: str, max_luminance: float = 0.09) -> str:
    """Clamp background luminance <= 0.09 and saturation <= 0.55 per P1 WCAG spec."""
    r, g, b = hex_to_rgb01(hex_color)
    h, l_hsl, s = colorsys.rgb_to_hls(r, g, b)
    s = min(s, 0.55)
    l_hsl = min(max(l_hsl, 0.14), 0.38)
    clamped = rgb01_to_hex(colorsys.hls_to_rgb(h, l_hsl, s))
    while relative_luminance(clamped) > max_luminance and l_hsl > 0.04:
        l_hsl -= 0.02
        clamped = rgb01_to_hex(colorsys.hls_to_rgb(h, l_hsl, s))
    return clamped


def enforce_ambient_palette(palette: dict[str, Any] | None) -> dict[str, Any]:
    """Return a WCAG-safe ambientPalette dict matching bridge_contract 2.1."""
    merged = dict(DEFAULT_AMBIENT_PALETTE)
    if palette:
        for k in merged:
            if k in palette and palette[k] not in (None, ""):
                merged[k] = palette[k]
    merged["dominant"] = clamp_background_color(str(merged["dominant"]), 0.09)
    merged["secondary"] = clamp_background_color(str(merged["secondary"]), 0.07)
    merged["surfaceTint"] = clamp_background_color(str(merged["surfaceTint"]), 0.06)
    merged["scrim"] = clamp_background_color(str(merged["scrim"]), 0.03)
    cr_primary = contrast_ratio("#F5F7FA", merged["dominant"])
    cr_secondary = contrast_ratio("#C4CCDC", merged["dominant"])
    merged["contrastPassed"] = (cr_primary >= 4.5) and (cr_secondary >= 4.5)
    return merged


def extract_cover_palette(image: Any, cover_key: str = "") -> dict[str, Any]:
    """Sample dominant/secondary/accent hues from a QImage and enforce WCAG contrast."""
    if image is None or getattr(image, "isNull", lambda: True)():
        return enforce_ambient_palette({"coverKey": cover_key, "source": "fallback"})
    from PySide6.QtCore import Qt

    tiny = image.scaled(24, 24, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.FastTransformation)
    buckets: dict[int, list[tuple[int, int, int, float]]] = {}
    for y in range(tiny.height()):
        for x in range(tiny.width()):
            c = tiny.pixelColor(x, y)
            if c.alpha() < 128:
                continue
            r, g, b = c.red(), c.green(), c.blue()
            h, l_hsl, s = colorsys.rgb_to_hls(r / 255.0, g / 255.0, b / 255.0)
            # Weight vivid mid-tone pixels higher than black/white letterbox borders
            weight = 0.25 + s * 1.6 if 0.08 < l_hsl < 0.92 else 0.1
            bin_id = int(h * 12) % 12
            buckets.setdefault(bin_id, []).append((r, g, b, weight))
    if not buckets:
        return enforce_ambient_palette({"coverKey": cover_key, "source": "fallback"})

    ranked = sorted(buckets.values(), key=lambda items: sum(t[3] for t in items), reverse=True)

    def _avg_hex(items: list[tuple[int, int, int, float]]) -> str:
        tw = sum(t[3] for t in items) or 1.0
        rr = sum(t[0] * t[3] for t in items) / tw
        gg = sum(t[1] * t[3] for t in items) / tw
        bb = sum(t[2] * t[3] for t in items) / tw
        return rgb01_to_hex((rr / 255.0, gg / 255.0, bb / 255.0))

    dom = _avg_hex(ranked[0])
    sec = _avg_hex(ranked[1]) if len(ranked) > 1 else dom
    dr, dg, db = hex_to_rgb01(dom)
    dh, dl, ds = colorsys.rgb_to_hls(dr, dg, db)
    accent = rgb01_to_hex(colorsys.hls_to_rgb(dh, max(0.58, min(0.76, dl + 0.28)), max(0.55, min(0.92, ds + 0.2))))
    on_accent = "#04101F" if relative_luminance(accent) > 0.35 else "#F5F7FA"
    return enforce_ambient_palette(
        {
            "dominant": dom,
            "secondary": sec,
            "accent": accent,
            "onAccent": on_accent,
            "surfaceTint": sec,
            "scrim": "#070A12",
            "source": "cover",
            "coverKey": cover_key,
        }
    )
