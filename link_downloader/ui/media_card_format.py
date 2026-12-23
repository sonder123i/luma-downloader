"""Text formatting and action rules shared by every media card mode.

Only presentation strings are built here: no URLs, credentials or local paths
are read from the item. Unknown values stay explicitly unknown instead of
collapsing to zero.
"""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QPointF, QSize, Qt
from PySide6.QtGui import QFont, QFontDatabase, QGuiApplication, QPainter, QTextLayout
from PySide6.QtWidgets import QSizePolicy, QWidget

from ..quality_details import SIZE_EXACT, SIZE_ESTIMATED, SIZE_UNKNOWN
from ..video_details import has_details

MODES = ("detail", "compact", "queue", "history")

# Row heights are shared with the virtual list so scroll math stays exact.
ROW_HEIGHT = {"detail": 132, "compact": 68, "queue": 88, "history": 80}

ACTION_LABELS = {
    "preview": "预览",
    "enqueue": "加入队列",
    "retry": "重试",
    "login": "重新登录",
    "pause": "暂停",
    "resume": "继续",
    "open": "打开",
    "locate": "定位",
    "relink": "重新定位",
    "details": "详情",
}

# Ordered by importance: the first allowed action becomes the primary button.
STATE_ACTIONS = {
    "parsing": (),
    "ready": ("enqueue", "preview"),
    "queued": ("preview",),
    "downloading": ("pause", "preview"),
    "processing": ("preview",),
    "paused": ("resume", "preview"),
    "completed": ("open", "locate", "preview"),
    "failed": ("retry", "preview"),
    "missing": ("relink",),
}

MODE_ACTIONS = {
    "detail": frozenset({"preview", "enqueue", "retry", "login", "open", "locate", "details"}),
    "compact": frozenset({"preview", "enqueue", "retry", "login"}),
    "queue": frozenset({"preview", "pause", "resume", "retry", "login"}),
    "history": frozenset({"preview", "open", "locate", "relink"}),
}

STATE_LABELS = {
    "parsing": "解析中",
    "ready": "待加入队列",
    "queued": "排队中",
    "downloading": "下载中",
    "processing": "处理中",
    "paused": "已暂停",
    "completed": "已完成",
    "failed": "下载失败",
    "missing": "文件缺失",
}

STATE_TONES = {
    "completed": "success",
    "failed": "error",
    "missing": "error",
    "paused": "warning",
}

_CJK_FONTS = (
    "msyh.ttc",
    "msyhbd.ttc",
    "msyhl.ttc",
    "simhei.ttf",
    "simsun.ttc",
    "Deng.ttf",
)


def ensure_cjk_fonts() -> tuple[str, ...]:
    """Load local Chinese faces into the offscreen font database.

    The offscreen platform ships no fonts, so every Chinese glyph would render
    as a box. Loading the system faces keeps screenshots readable without
    opening a real window. Returns the CJK families now available.
    """
    if QGuiApplication.instance() is None:
        return ()
    known = set(QFontDatabase.families())
    if not any(name in known for name in ("Microsoft YaHei UI", "Microsoft YaHei", "SimHei")):
        folder = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
        for name in _CJK_FONTS:
            path = folder / name
            if path.exists():
                QFontDatabase.addApplicationFont(str(path))
        known = set(QFontDatabase.families())
    return tuple(sorted(name for name in known if any(
        key in name for key in ("YaHei", "SimHei", "SimSun", "DengXian", "Noto Sans CJK")
    )))


def format_duration(duration_ms) -> str:
    """Milliseconds to `m:ss` or `h:mm:ss`; unknown and non-positive are blank."""
    if not isinstance(duration_ms, int) or isinstance(duration_ms, bool) or duration_ms <= 0:
        return ""
    total = duration_ms // 1000
    hours, rest = divmod(total, 3600)
    minutes, seconds = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes}:{seconds:02d}"


def format_size(size_bytes, estimated: bool = False) -> str:
    """Human readable size; missing values stay unknown, estimates say so."""
    if not isinstance(size_bytes, int) or isinstance(size_bytes, bool) or size_bytes < 0:
        return "大小未知"
    if size_bytes < 1024:
        text = f"{size_bytes} B"
    else:
        value = float(size_bytes)
        for unit in ("KB", "MB", "GB", "TB"):
            value /= 1024.0
            if value < 1024 or unit == "TB":
                text = f"{value:.1f} {unit}" if value < 10 else f"{value:.0f} {unit}"
                break
    return f"约 {text}" if estimated else text


def format_progress(progress) -> str | None:
    """Progress as a whole percent; None means indeterminate, never zero."""
    if progress is None or isinstance(progress, bool):
        return None
    try:
        value = float(progress)
    except (TypeError, ValueError):
        return None
    value = min(1.0, max(0.0, value))
    if value >= 1.0:
        return "100%"
    return f"{int(value * 100)}%"


def meta_text(item) -> str:
    if item is None:
        return ""
    return " · ".join(part for part in (item.platform, item.author) if part)


def stats_text(item) -> str:
    if item is None:
        return ""
    parts = []
    duration = format_duration(item.duration_ms)
    if duration:
        parts.append(duration)
    if item.published:
        parts.append(item.published)
    parts.append(format_size(item.size_bytes, item.estimated))
    return " · ".join(parts)


def quality_text(item) -> str:
    if item is None:
        return ""
    return str(item.quality or "").strip()


def quality_detail_text(item) -> str:
    """One short line of real candidate properties for the selected quality.

    Reads only sanitised presentation fields. Missing properties stay unknown
    instead of becoming zeros, and an estimate is always labelled as such.
    """
    if item is None or item.state not in ("ready", "queued", "downloading", "processing", "paused"):
        return ""
    details = getattr(item, "quality_details", None)
    if not isinstance(details, dict) or not details:
        return ""
    key = getattr(item, "quality_key", "") or "auto"
    fields = details.get(key)
    if not isinstance(fields, dict):
        # A height absent from the details must never borrow another
        # candidate's properties.
        return ""
    parts = []
    width, height = fields.get("width"), fields.get("height")
    if width and height:
        parts.append(f"{width}×{height}")
    elif height:
        parts.append(f"{height}p")
    fps = fields.get("fps")
    if fps:
        parts.append(f"{fps:g}fps")
    codecs = "/".join(c for c in (fields.get("vcodec"), fields.get("acodec")) if c)
    if codecs:
        parts.append(codecs)
    container = fields.get("container")
    if container:
        parts.append(container)
    if not fields.get("audio"):
        parts.append("无音轨" if fields.get("silent") else "音轨未知")
    note = {
        SIZE_EXACT: "来源大小",
        SIZE_ESTIMATED: "预估，非成品保证",
        SIZE_UNKNOWN: "大小未知",
    }.get(fields.get("size_kind"), "大小未知")
    parts.append(note)
    return " · ".join(parts)


def state_label(item, login_required: bool = False) -> str:
    """Status line: controller text wins, the card never parses error strings."""
    if item is None:
        return ""
    if login_required and item.state == "failed":
        return "登录已过期，请重新登录"
    if item.status_text:
        return item.status_text
    return STATE_LABELS.get(item.state, "")


def status_tone(item) -> str:
    if item is None:
        return "normal"
    return STATE_TONES.get(item.state, "normal")


def actions_for(mode: str, item, login_required: bool = False) -> tuple[str, ...]:
    """Actions the card may offer, filtered by state and mode."""
    if item is None:
        return ()
    names = list(STATE_ACTIONS.get(item.state, ()))
    if login_required and item.state == "failed":
        names = ["login"] + [name for name in names if name != "login"]
    # A details entry exists only for a single result that really carries
    # details. Old metadata keeps exactly its previous actions.
    if item.state == "ready" and has_details(getattr(item, "video_details", None)):
        names.append("details")
    allowed = MODE_ACTIONS.get(mode, frozenset())
    return tuple(name for name in names if name in allowed)


def progress_visible(mode: str, item) -> bool:
    """Queue rows always show the progress area; others only while transferring."""
    if item is None:
        return False
    if mode == "queue":
        return True
    return item.state in {"downloading", "processing", "paused"}


class ElidedText(QWidget):
    """Plain-text label that elides to a fixed number of lines.

    QLabel would either clip mid-glyph or interpret HTML; drawing with
    QTextLayout keeps external text plain, keeps the tooltip with the full
    value, and lets tests read exactly what is on screen.
    """

    def __init__(self, text: str = "", max_lines: int = 1, parent=None):
        super().__init__(parent)
        self._full = ""
        self._shown = ""
        self._max_lines = max(1, int(max_lines))
        self._color = "#17233a"
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802 - Qt naming
        self._full = " ".join(str(text or "").split())
        self.setToolTip(self._full)
        self.setAccessibleName(self._full)
        self._reflow()

    def text(self) -> str:  # noqa: N802 - Qt naming
        return self._full

    def shown_text(self) -> str:
        return self._shown

    def set_max_lines(self, lines: int) -> None:
        self._max_lines = max(1, int(lines))
        self._reflow()

    def set_text_color(self, color: str) -> None:
        self._color = color
        self.update()

    def set_pixel_size(self, size: int, weight: QFont.Weight = QFont.Weight.Normal) -> None:
        font = QFont(self.font())
        font.setPixelSize(int(size))
        font.setWeight(weight)
        self.setFont(font)
        self._reflow()

    def height_for_lines(self) -> int:
        return self.fontMetrics().lineSpacing() * self._max_lines + 2

    def _normalized_width(self) -> int:
        return max(24, self.width())

    def _reflow(self) -> None:
        self._shown = self._compute_shown()
        self.setFixedHeight(self.height_for_lines())
        self.update()

    def _compute_shown(self) -> str:
        text = self._full
        if not text:
            return ""
        width = self._normalized_width()
        layout = QTextLayout(text, self.font())
        layout.beginLayout()
        lines = 0
        last_start = last_length = 0
        while lines < self._max_lines:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(width)
            last_start, last_length = line.textStart(), line.textLength()
            lines += 1
        layout.endLayout()
        end = last_start + last_length
        if end >= len(text):
            return text
        last = text[last_start:end]
        metrics = self.fontMetrics()
        while last and metrics.horizontalAdvance(last + "…") > width:
            last = last[:-1]
        return text[:last_start] + last.rstrip() + "…"

    def resizeEvent(self, event):  # noqa: N802 - Qt naming
        super().resizeEvent(event)
        self._reflow()

    def paintEvent(self, event):  # noqa: N802 - Qt naming
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
        painter.setPen(self._color)
        painter.setFont(self.font())
        if not self._shown:
            return
        layout = QTextLayout(self._shown, self.font())
        layout.beginLayout()
        y = 0.0
        lines = 0
        while lines < self._max_lines:
            line = layout.createLine()
            if not line.isValid():
                break
            line.setLineWidth(self._normalized_width())
            line.setPosition(QPointF(0.0, y))
            y += line.height()
            lines += 1
        layout.endLayout()
        layout.draw(painter, QPointF(0.0, 0.0))

    def sizeHint(self) -> QSize:  # noqa: N802 - Qt naming
        return QSize(120, self.height_for_lines())
