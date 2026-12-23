"""Luma's own desktop completion toast.

A small frameless, non-activating window shown in the primary screen's
available corner instead of the Windows balloon that would otherwise display
the portable ``pythonw.exe`` identity ("Python").  It follows the workbench
theme (light/dark/contrast), uses a neutral surface, a thin border and a single
blue accent, and keeps the original ``luma.ico`` mark untouched.

The popup is entirely in-process: no registry writes, no Start Menu shortcut
and no AppUserModelID changes are required.
"""

from __future__ import annotations

import os
import struct
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QEasingCurve,
    QElapsedTimer,
    QEvent,
    QPoint,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QImage,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from .brand import ASSETS, BRAND, DISPLAY_NAME, app_icon

TOAST_WIDTH = 360
AUTO_DISMISS_MS = 4500
FADE_MS = 160
SCREEN_MARGIN = 18

THEMES: dict[str, dict[str, str]] = {
    "light": {
        "bg": "#FFFFFF", "border": "#D8DEE6", "text": "#1B1F24",
        "sub": "#5A6472", "accent": "#2563EB", "hover": "#EEF2F7",
        "close": "#5A6472", "surface": "#EEF1F5",
    },
    "dark": {
        "bg": "#1C1F24", "border": "#343A43", "text": "#F3F5F8",
        "sub": "#AAB3BF", "accent": "#5B8CFF", "hover": "#2A2F37",
        "close": "#AAB3BF", "surface": "#111317",
    },
    "contrast": {
        "bg": "#000000", "border": "#FFFFFF", "text": "#FFFFFF",
        "sub": "#E6E6E6", "accent": "#7FB0FF", "hover": "#1B1B1B",
        "close": "#FFFFFF", "surface": "#000000",
    },
}


ICON_SIZE = 18
BAR_INSET_X = 15.0
CONTENT_LEFT = 28


def _largest_ico_frame(path: Path) -> bytes:
    """Return the largest image payload embedded in a .ico container."""
    try:
        data = path.read_bytes()
    except OSError:
        return b""
    if len(data) < 6:
        return b""
    reserved, kind, count = struct.unpack_from("<HHH", data, 0)
    if reserved != 0 or kind != 1 or count <= 0:
        return b""
    best_key: tuple[int, int, int] | None = None
    best_payload = b""
    for index in range(count):
        header = 6 + index * 16
        if header + 16 > len(data):
            break
        width, height, _colors, _reserved, _planes, bpp, size, offset = struct.unpack_from(
            "<BBBBHHII", data, header)
        if size <= 0 or offset + size > len(data):
            continue
        dim = 256 if width == 0 else width
        tall = 256 if height == 0 else height
        key = (max(dim, tall), int(bpp), int(size))
        if best_key is None or key > best_key:
            best_key = key
            best_payload = data[offset:offset + size]
    return best_payload


def _crisp_icon_pixmap(size: int = ICON_SIZE) -> QPixmap:
    """Scale the largest luma.ico frame with smooth filtering for HiDPI."""
    app = QGuiApplication.instance()
    ratio = 1.0
    if app is not None:
        try:
            screen = app.primaryScreen()
            if screen is not None:
                ratio = max(1.0, min(4.0, float(screen.devicePixelRatio())))
        except Exception:
            ratio = 1.0
    target = max(1, int(round(size * ratio)))
    payload = _largest_ico_frame(ASSETS / "luma.ico")
    if payload:
        source = QImage()
        if source.loadFromData(payload, "PNG") and not source.isNull():
            if source.width() > target or source.height() > target:
                source = source.scaled(
                    target, target,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            pixmap = QPixmap.fromImage(source)
            if pixmap.width() != target or pixmap.height() != target:
                pixmap = pixmap.scaled(
                    target, target,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            pixmap.setDevicePixelRatio(ratio)
            return pixmap
    return app_icon().pixmap(QSize(size, size))


def clean_text(value: Any, limit: int = 160) -> str:
    """Single-line, printable, bounded text for the toast."""
    raw = str(value or "")
    cleaned = "".join(ch if ch.isprintable() else " " for ch in raw)
    return " ".join(cleaned.split())[:limit].strip()


def _reduce_motion_requested() -> bool:
    flag = os.environ.get("LINK_REDUCE_MOTION", "").strip().lower()
    if flag in {"1", "true", "yes", "on"}:
        return True
    if flag in {"0", "false", "no", "off"}:
        return False
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            enabled = wintypes.BOOL(1)
            # SPI_GETCLIENTAREAANIMATION: user's "Show animations" setting.
            ok = ctypes.windll.user32.SystemParametersInfoW(
                0x1042, 0, ctypes.byref(enabled), 0)
            if ok:
                return not bool(enabled.value)
        except Exception:
            pass
    return False


def desktop_available() -> bool:
    """False for headless/offscreen platforms where a toast cannot be shown."""
    app = QGuiApplication.instance()
    if app is None:
        return False
    try:
        name = str(app.platformName() or "").strip().lower()
    except Exception:
        name = ""
    if name in {"", "offscreen", "minimal", "vnc", "eglfs", "linuxfb"}:
        return False
    try:
        screen = app.primaryScreen()
        if screen is None:
            return False
        rect = screen.availableGeometry()
        return rect.width() > 0 and rect.height() > 0
    except Exception:
        return False


def detect_theme() -> str:
    """Best-effort light/dark theme for a standalone popup."""
    app = QGuiApplication.instance()
    if app is not None:
        try:
            hints = app.styleHints()
            scheme = getattr(hints, "colorScheme", None)
            value = scheme() if callable(scheme) else None
            name = str(getattr(value, "name", value) or "").lower()
            if "dark" in name:
                return "dark"
            if "light" in name:
                return "light"
        except Exception:
            pass
        try:
            window = app.palette().window().color()
            return "dark" if window.lightness() < 128 else "light"
        except Exception:
            pass
    return "light"


class ToastPopup(QWidget):
    """One reusable Luma completion toast (no system notification identity)."""

    activated = Signal()
    dismissed = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        theme: str = "light",
        timeout_ms: int = AUTO_DISMISS_MS,
        animate: bool | None = None,
    ) -> None:
        flags = (
            Qt.WindowType.Tool
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        super().__init__(parent, flags)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, False)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setWindowTitle(DISPLAY_NAME)
        self.setFixedWidth(TOAST_WIDTH)
        self._timeout_ms = max(50, int(timeout_ms))
        self._remaining_ms = self._timeout_ms
        self._elapsed = QElapsedTimer()
        self._paused = False
        self._theme_name = "light"
        self._colors = THEMES["light"]
        self._title_text = "下载完成"
        self._body_text = ""
        self._animate = (not _reduce_motion_requested()) if animate is None else bool(animate)
        self._fade: QPropertyAnimation | None = None

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.dismiss)

        self._build_ui()
        self.apply_theme(theme)
        self._sync_labels()

    # --------------------------------------------------------------- building
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(CONTENT_LEFT, 12, 12, 13)
        root.setSpacing(4)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(7)
        self.icon_label = QLabel(self)
        self.icon_label.setObjectName("toastIcon")
        self.icon_label.setFixedSize(ICON_SIZE, ICON_SIZE)
        self.icon_label.setScaledContents(False)
        self.icon_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        pixmap = _crisp_icon_pixmap(ICON_SIZE)
        if isinstance(pixmap, QPixmap) and not pixmap.isNull():
            self.icon_label.setPixmap(pixmap)
        else:
            self.icon_label.setStyleSheet("background: transparent;")
            self.icon_label.setText("L")
            self.icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.brand_label = QLabel(str(BRAND), self)
        self.brand_label.setObjectName("toastBrand")
        self.brand_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        brand_font = QFont(self.font())
        brand_font.setPointSizeF(9.5)
        brand_font.setWeight(QFont.Weight.DemiBold)
        self.brand_label.setFont(brand_font)
        self.close_button = QPushButton("×", self)
        self.close_button.setObjectName("toastClose")
        self.close_button.setFixedSize(22, 22)
        self.close_button.setFlat(True)
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.close_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.close_button.setAccessibleName("关闭通知")
        self.close_button.setToolTip("关闭通知")
        self.close_button.clicked.connect(self.dismiss)
        top.addWidget(self.icon_label)
        top.addWidget(self.brand_label)
        top.addStretch(1)
        top.addWidget(self.close_button)
        root.addLayout(top)

        self.title_label = QLabel(self)
        self.title_label.setObjectName("toastTitle")
        self.title_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.title_label.setTextFormat(Qt.TextFormat.PlainText)
        title_font = QFont(self.font())
        title_font.setPointSizeF(10.5)
        title_font.setWeight(QFont.Weight.Bold)
        self.title_label.setFont(title_font)
        self.title_label.setFixedHeight(21)

        self.body_label = QLabel(self)
        self.body_label.setObjectName("toastBody")
        self.body_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.body_label.setTextFormat(Qt.TextFormat.PlainText)
        body_font = QFont(self.font())
        body_font.setPointSizeF(9.0)
        self.body_label.setFont(body_font)
        self.body_label.setFixedHeight(18)

        root.addWidget(self.title_label)
        root.addWidget(self.body_label)
        self.setAccessibleName("Luma 下载完成通知")

    # ----------------------------------------------------------------- theme
    def apply_theme(self, theme: str) -> None:
        name = str(theme or "").strip().lower()
        if name in {"day", "light"}:
            name = "light"
        elif name in {"night", "dark"}:
            name = "dark"
        elif name != "contrast":
            name = detect_theme()
        if name not in THEMES:
            name = "light"
        self._theme_name = name
        colors = THEMES[name]
        self._colors = colors
        self.setStyleSheet(
            "QLabel#toastBrand { color: %(text)s; background: transparent; }"
            "QLabel#toastTitle { color: %(text)s; background: transparent; }"
            "QLabel#toastBody { color: %(sub)s; background: transparent; }"
            "QLabel#toastIcon { background: transparent; }"
            "QPushButton#toastClose { color: %(close)s; background: transparent;"
            " border: none; font-size: 15px; font-weight: 600; }"
            "QPushButton#toastClose:hover { background: %(hover)s; border-radius: 11px; }"
            % colors
        )
        self.update()

    @property
    def theme_name(self) -> str:
        return self._theme_name

    # ---------------------------------------------------------------- content
    def _text_width(self) -> int:
        return max(80, TOAST_WIDTH - CONTENT_LEFT - 12 - 4)

    def _sync_labels(self) -> None:
        width = self._text_width()
        title_metrics = QFontMetrics(self.title_label.font())
        body_metrics = QFontMetrics(self.body_label.font())
        self.title_label.setText(
            title_metrics.elidedText(self._title_text, Qt.TextElideMode.ElideRight, width))
        self.body_label.setText(
            body_metrics.elidedText(self._body_text, Qt.TextElideMode.ElideRight, width))
        self.title_label.setToolTip("")
        self.body_label.setToolTip("")
        self.adjustSize()
        height = max(86, min(118, self.sizeHint().height()))
        self.resize(TOAST_WIDTH, height)

    def _place(self) -> None:
        app = QGuiApplication.instance()
        screen = app.primaryScreen() if app is not None else None
        try:
            rect = screen.availableGeometry() if screen is not None else QRect(0, 0, 1280, 720)
        except Exception:
            rect = QRect(0, 0, 1280, 720)
        x = rect.x() + rect.width() - self.width() - SCREEN_MARGIN
        y = rect.y() + rect.height() - self.height() - SCREEN_MARGIN
        self.move(QPoint(max(rect.x(), x), max(rect.y(), y)))

    def show_message(
        self,
        title: str,
        body: str,
        *,
        theme: str | None = None,
        timeout_ms: int | None = None,
    ) -> None:
        """Show or update the single toast in place (never stacks windows)."""
        if theme:
            self.apply_theme(theme)
        self._title_text = clean_text(title) or "下载完成"
        self._body_text = clean_text(body)
        self._sync_labels()
        self._place()
        self._remaining_ms = max(50, int(timeout_ms or self._timeout_ms))
        self._paused = False
        visible = self.isVisible()
        if not visible and self._animate:
            self._start_fade_in()
        elif not self._animate:
            self.setWindowOpacity(1.0)
        self.show()
        if self._animate and not visible:
            self.raise_()
        self._timer.start(self._remaining_ms)
        self._elapsed.restart()

    def _start_fade_in(self) -> None:
        try:
            self.setWindowOpacity(0.0)
            animation = QPropertyAnimation(self, b"windowOpacity", self)
            animation.setDuration(FADE_MS)
            animation.setStartValue(0.0)
            animation.setEndValue(1.0)
            animation.setEasingCurve(QEasingCurve.Type.OutCubic)
            animation.start()
            self._fade = animation
        except Exception:
            self.setWindowOpacity(1.0)

    @property
    def title_text(self) -> str:
        return self._title_text

    @property
    def body_text(self) -> str:
        return self._body_text

    # ------------------------------------------------------------- lifecycle
    def dismiss(self) -> None:
        self._timer.stop()
        if self._fade is not None:
            try:
                self._fade.stop()
            except Exception:
                pass
        self._paused = False
        was_visible = self.isVisible()
        self.hide()
        try:
            self.setWindowOpacity(1.0)
        except Exception:
            pass
        if was_visible:
            self.dismissed.emit()

    def shutdown(self) -> None:
        """Stop timers/animation and release the native window."""
        self.dismiss()
        self.close()

    def closeEvent(self, event: Any) -> None:
        self._timer.stop()
        if self._fade is not None:
            try:
                self._fade.stop()
            except Exception:
                pass
        self._fade = None
        super().closeEvent(event)

    def enterEvent(self, event: Any) -> None:
        if self._timer.isActive():
            elapsed = int(self._elapsed.elapsed()) if self._elapsed.isValid() else 0
            self._remaining_ms = max(0, self._remaining_ms - elapsed)
            self._timer.stop()
        self._paused = True
        super().enterEvent(event)

    def leaveEvent(self, event: Any) -> None:
        self._paused = False
        if self.isVisible():
            self._remaining_ms = max(100, self._remaining_ms)
            self._timer.start(self._remaining_ms)
            self._elapsed.restart()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.activated.emit()
            self.dismiss()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: Any) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self.dismiss()
            event.accept()
            return
        super().keyPressEvent(event)

    def resizeEvent(self, event: Any) -> None:
        super().resizeEvent(event)
        if hasattr(self, "title_label"):
            self._sync_labels_elide_only()

    def _sync_labels_elide_only(self) -> None:
        width = self._text_width()
        self.title_label.setText(
            QFontMetrics(self.title_label.font()).elidedText(
                self._title_text, Qt.TextElideMode.ElideRight, width))
        self.body_label.setText(
            QFontMetrics(self.body_label.font()).elidedText(
                self._body_text, Qt.TextElideMode.ElideRight, width))

    # --------------------------------------------------------------- painting
    def paintEvent(self, event: Any) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0)
        path = QPainterPath()
        path.addRoundedRect(rect, 13.0, 13.0)
        painter.fillPath(path, QColor(self._colors["bg"]))
        painter.setPen(QPen(QColor(self._colors["border"]), 1.0))
        painter.drawPath(path)
        bar_height = max(14.0, self.height() - 30.0)
        # Inset accent bar with rounded caps; keeps breathing room from the
        # card's outer corner curve and never crowds the brand icon/text.
        bar = QRectF(BAR_INSET_X, (self.height() - bar_height) / 2.0, 3.0, bar_height)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self._colors["accent"]))
        painter.drawRoundedRect(bar, 1.5, 1.5)
        painter.end()


def render_preview(path: str, *, title: str = "批量下载完成", body: str = "已完成 13 项",
                   width: int = 420, height: int = 250) -> bool:
    """Render the light and dark toast swatches into one review PNG."""
    app = QGuiApplication.instance()
    if app is None:
        return False
    image = QPixmap(width * 2, height)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    for index, theme in enumerate(("light", "dark")):
        colors = THEMES[theme]
        panel = QRect(index * width, 0, width, height)
        painter.fillRect(panel, QColor(colors["surface"]))
        popup = ToastPopup(theme=theme, timeout_ms=60000, animate=False)
        popup.show_message(title, body, theme=theme, timeout_ms=60000)
        try:
            app.processEvents()
            grab = popup.grab()
            if not grab.isNull():
                x = panel.x() + (width - grab.width()) // 2
                y = panel.y() + (height - grab.height()) // 2
                painter.drawPixmap(x, y, grab)
        finally:
            popup.shutdown()
            popup.deleteLater()
            app.processEvents()
    painter.end()
    return bool(image.save(path, "PNG"))
