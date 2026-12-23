"""Reusable presentation widgets shared by every page."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QIcon
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..brand import ASSETS, BRAND
from . import theme as theme_module
from .icons import icon_from_tokens


def elide_middle(text: str, limit: int = 72) -> str:
    """Shorten a long path or title in the middle so both ends stay readable."""
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    keep = max(4, (limit - 1) // 2)
    return f"{text[:keep]}…{text[-keep:]}"


def elide_left(text: str, limit: int = 56) -> str:
    """Keep the file name readable and drop the start of a long path."""
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    return f"…{text[-(limit - 1):]}"


class Card(QFrame):
    """Rounded surface used for the main sections of a page."""

    def __init__(self, parent=None, *, flat: bool = False, padding: int = 18,
                 spacing: int = 10, shadow: bool = False):
        super().__init__(parent)
        self.setObjectName("cardFlat" if flat else "card")
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(padding, padding - 2, padding, padding - 2)
        self.body.setSpacing(spacing)
        if shadow:
            effect = QGraphicsDropShadowEffect(self)
            effect.setBlurRadius(24)
            effect.setOffset(0, 4)
            effect.setColor(QColor(20, 30, 50, 40))
            self.setGraphicsEffect(effect)

    def add(self, widget, stretch: int = 0):
        self.body.addWidget(widget, stretch)
        return widget

    def add_layout(self, layout, stretch: int = 0):
        self.body.addLayout(layout, stretch)
        return layout

    def add_title(self, text: str) -> QLabel:
        label = QLabel(text)
        label.setObjectName("sectionTitle")
        self.body.addWidget(label)
        return label


class PageHeader(QWidget):
    """Large page title with a quiet subtitle and an optional right slot."""

    def __init__(self, title: str, subtitle: str = "", parent=None):
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        text_column = QVBoxLayout()
        text_column.setSpacing(2)
        self.title = QLabel(title)
        self.title.setObjectName("pageTitle")
        self.subtitle = QLabel(subtitle)
        self.subtitle.setObjectName("pageSubtitle")
        self.subtitle.setVisible(bool(subtitle))
        text_column.addWidget(self.title)
        text_column.addWidget(self.subtitle)
        layout.addLayout(text_column, 1)
        self.extra = QHBoxLayout()
        self.extra.setSpacing(8)
        layout.addLayout(self.extra)

    def set_subtitle(self, text: str) -> None:
        self.subtitle.setText(text)
        self.subtitle.setVisible(bool(text))

    def add_action(self, widget) -> None:
        self.extra.addWidget(widget)


class EmptyState(QWidget):
    """Centered placeholder used when a list has nothing to show yet."""

    def __init__(self, title: str, body: str = "", *, glyph: str = "info", parent=None):
        super().__init__(parent)
        self.setObjectName("emptyState")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 26, 18, 26)
        layout.setSpacing(8)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.glyph = QLabel()
        self.glyph.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.glyph.setFixedHeight(34)
        self.title = QLabel(title)
        self.title.setObjectName("emptyTitle")
        self.title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body = QLabel(body)
        self.body.setObjectName("emptyBody")
        self.body.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.body.setWordWrap(True)
        self.body.setMinimumWidth(300)
        self.body.setMaximumWidth(360)
        self.body.setVisible(bool(body))
        layout.addWidget(self.glyph)
        layout.addWidget(self.title)
        layout.addWidget(self.body)
        self._glyph_name = glyph
        self.refresh(theme_module.LIGHT)

    def set_text(self, title: str, body: str = "") -> None:
        self.title.setText(title)
        self.body.setText(body)
        self.body.setVisible(bool(body))

    def refresh(self, palette) -> None:
        self.glyph.setPixmap(icon_from_tokens(self._glyph_name, palette, size=30).pixmap(30, 30))


class NavButton(QToolButton):
    """Sidebar entry with an icon and a label."""

    def __init__(self, text: str, glyph: str, parent=None):
        super().__init__(parent)
        self.setObjectName("navButton")
        self.setText(text)
        self.setCheckable(True)
        self.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.setIconSize(QSize(18, 18))
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.setMinimumHeight(38)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName(text)
        self._glyph = glyph
        self._compact = False

    def set_compact(self, compact: bool) -> None:
        self._compact = compact
        self.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonIconOnly if compact
            else Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )
        self.setToolTip(self.text() if compact else "")
        self.setProperty("compact", "true" if compact else "false")
        self.style().unpolish(self)
        self.style().polish(self)
        if compact:
            self.setFixedWidth(44)
            self.setMinimumHeight(40)
        else:
            self.setMinimumWidth(0)
            self.setMaximumWidth(16777215)

    def refresh(self, palette) -> None:
        self.setIcon(icon_from_tokens(self._glyph, palette, active=False, size=18))


class SideBar(QWidget):
    """Left Gemini / Material 3 Expressive navigation drawer & compact rail."""

    navigate = Signal(int)
    themeRequested = Signal()
    settingsRequested = Signal()
    compactToggled = Signal(bool)

    def __init__(self, entries, parent=None, *, version: str = ""):
        super().__init__(parent)
        self.setObjectName("sidebar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedWidth(220)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 16, 12, 12)
        layout.setSpacing(6)

        header_row = QHBoxLayout()
        header_row.setContentsMargins(4, 0, 2, 0)
        header_row.setSpacing(8)

        self.mark = QLabel()
        self.mark.setObjectName("brandEmblem")
        self.mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.mark.setFixedSize(34, 34)
        header_row.addWidget(self.mark)

        self.brand = QLabel(BRAND)
        self.brand.setObjectName("brandTitle")
        header_row.addWidget(self.brand, 1)

        self.collapse_button = QToolButton(self)
        self.collapse_button.setObjectName("sidebarToggle")
        self.collapse_button.setFixedSize(30, 30)
        self.collapse_button.setIconSize(QSize(16, 16))
        self.collapse_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.collapse_button.setToolTip("折叠或展开侧边栏")
        self.collapse_button.setAccessibleName("折叠侧边栏")
        self.collapse_button.clicked.connect(self._toggle_manual_compact)
        header_row.addWidget(self.collapse_button)
        layout.addLayout(header_row)
        layout.addSpacing(12)

        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons = []
        for index, (glyph, label) in enumerate(entries):
            button = NavButton(label, glyph, self)
            button.setMinimumHeight(40)
            self.group.addButton(button, index)
            button.clicked.connect(lambda _checked=False, i=index: self.navigate.emit(i))
            layout.addWidget(button)
            self.buttons.append(button)
        layout.addStretch(1)

        self.version = QLabel(version)
        self.version.setObjectName("brandSubtitle")
        self.version.setContentsMargins(6, 0, 6, 2)
        self.version.setVisible(bool(version))
        layout.addWidget(self.version)

        footer_shell = QFrame(self)
        footer_shell.setObjectName("sidebarFooterPill")
        self.footer_shell = footer_shell
        footer = QHBoxLayout(footer_shell)
        footer.setContentsMargins(6, 6, 6, 6)
        footer.setSpacing(6)
        self.footer_layout = footer
        self.theme_button = QToolButton(self)
        self.theme_button.setObjectName("navButton")
        self.theme_button.setText("主题")
        self.theme_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.theme_button.setToolTip("切换浅色 / 深色主题")
        self.theme_button.setAccessibleName("切换主题")
        self.theme_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.theme_button.setIconSize(QSize(18, 18))
        self.theme_button.clicked.connect(self.themeRequested.emit)
        self.settings_button = QToolButton(self)
        self.settings_button.setObjectName("navButton")
        self.settings_button.setText("设置")
        self.settings_button.setToolTip("设置中心")
        self.settings_button.setAccessibleName("设置中心")
        self.settings_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.settings_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.settings_button.setIconSize(QSize(18, 18))
        self.settings_button.clicked.connect(self.settingsRequested.emit)
        footer.addWidget(self.theme_button)
        footer.addWidget(self.settings_button, 1)
        layout.addWidget(footer_shell)

        self._compact = False
        self._manual_override = False
        self._theme_mode = "system"
        self._resolved = "light"
        self.refresh(theme_module.LIGHT)

    def _toggle_manual_compact(self) -> None:
        self._manual_override = True
        next_compact = not self._compact
        self.set_compact(next_compact)
        self.compactToggled.emit(next_compact)

    def has_manual_override(self) -> bool:
        return self._manual_override

    def set_current(self, index: int) -> None:
        button = self.group.button(index)
        if button is not None and not button.isChecked():
            button.setChecked(True)

    def current_index(self) -> int:
        checked = self.group.checkedId()
        return -1 if checked is None else checked

    def set_theme_mode(self, mode: str, resolved: str) -> None:
        self._theme_mode = mode
        self._resolved = resolved
        self.refresh(theme_module.palette_for(resolved))

    def set_compact(self, compact: bool) -> None:
        if compact == self._compact:
            return
        self._compact = compact
        self.setFixedWidth(68 if compact else 220)
        self.mark.setVisible(not compact)
        self.brand.setVisible(not compact)
        self.version.setVisible(not compact and bool(self.version.text()))
        self.collapse_button.setFixedSize(44 if compact else 30, 34 if compact else 30)
        self.collapse_button.setToolTip("展开侧边栏" if compact else "折叠侧边栏")
        for button in self.buttons:
            button.set_compact(compact)
        self.settings_button.setText("" if compact else "设置")
        self.settings_button.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonIconOnly if compact
            else Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )
        self.theme_button.setText("" if compact else ("浅色" if self._resolved == "dark" else "深色"))
        self.theme_button.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonIconOnly if compact
            else Qt.ToolButtonStyle.ToolButtonTextBesideIcon
        )
        for btn in (self.theme_button, self.settings_button):
            if compact:
                btn.setFixedWidth(36)
                btn.setMinimumHeight(34)
            else:
                btn.setMinimumWidth(0)
                btn.setMaximumWidth(16777215)
                btn.setMinimumHeight(0)
        self.footer_layout.setDirection(
            QVBoxLayout.Direction.TopToBottom if compact else QHBoxLayout.Direction.LeftToRight
        )
        self.footer_layout.setAlignment(
            Qt.AlignmentFlag.AlignHCenter if compact else Qt.AlignmentFlag(0)
        )
        self.footer_layout.setContentsMargins(4 if compact else 6, 6, 4 if compact else 6, 6)
        self.theme_button.setToolTip("切换浅色 / 深色主题")
        self.settings_button.setToolTip("设置中心")
        self._repolish_compact(self.theme_button, compact)
        self._repolish_compact(self.settings_button, compact)

    @staticmethod
    def _repolish_compact(widget, compact: bool) -> None:
        widget.setProperty("compact", "true" if compact else "false")
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    def refresh(self, palette) -> None:
        for button in self.buttons:
            button.refresh(palette)
        theme_glyph = "sun" if self._resolved == "dark" else "moon"
        self.theme_button.setIcon(
            icon_from_tokens(theme_glyph, palette, size=18)
        )
        if not self._compact:
            self.theme_button.setText("浅色" if self._resolved == "dark" else "深色")
        self.settings_button.setIcon(icon_from_tokens("settings", palette, size=18))
        self.collapse_button.setIcon(icon_from_tokens("sidebar-toggle", palette, size=16))
        self.settings_button.setToolTip("设置中心")
        self.theme_button.setToolTip("切换浅色 / 深色主题")
        variant = "night" if self._resolved == "dark" else "day"
        logo = QIcon(str(ASSETS / f"luma-{variant}.svg"))
        self.mark.setPixmap(logo.pixmap(QSize(32, 32), self.devicePixelRatioF()))


class ToolbarRow(QWidget):
    """Thin horizontal strip used above lists for filters and actions."""

    def __init__(self, parent=None, *, spacing: int = 8):
        super().__init__(parent)
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(spacing)

    def add(self, widget, stretch: int = 0):
        self.row.addWidget(widget, stretch)
        return widget

    def stretch(self) -> None:
        self.row.addStretch(1)
