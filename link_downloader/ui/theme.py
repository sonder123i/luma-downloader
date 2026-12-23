"""Light and dark theme tokens plus the application-wide stylesheet.

The stylesheet is generated from a small palette so both modes stay in sync.
Qt's own palette is also filled in, which keeps dialogs, menus and native
sub-controls readable outside the styled widgets.
"""

from __future__ import annotations

import tempfile
from dataclasses import dataclass
from pathlib import Path
from string import Template

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPalette, QPen, QPixmap
from PySide6.QtWidgets import QApplication

MODE_KEY = "linkDownloaderThemeMode"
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


@dataclass(frozen=True)
class Palette:
    """Named colours used by the stylesheet and by custom painting."""

    name: str
    bg: str
    bg_alt: str
    surface: str
    surface_alt: str
    surface_hover: str
    border: str
    border_strong: str
    text: str
    text_muted: str
    text_faint: str
    accent: str
    accent_hover: str
    accent_pressed: str
    accent_soft: str
    accent_text: str
    success: str
    success_soft: str
    danger: str
    danger_soft: str
    warning: str
    shadow: str
    selection: str
    selection_text: str
    tertiary: str = "#5d59a8"
    tertiary_soft: str = "#e5e1ff"
    warning_soft: str = "#fff0d4"
    surface_container: str = "#edf2fa"
    surface_container_high: str = "#e4ecf7"
    surface_container_highest: str = "#dce5f3"


LIGHT = Palette(
    name="light",
    bg="#f3f6fc",
    bg_alt="#eaf0f9",
    surface="#ffffff",
    surface_alt="#f8faff",
    surface_hover="#e4ecf7",
    border="#dbe3f0",
    border_strong="#bcc8dc",
    text="#101b2d",
    text_muted="#445269",
    text_faint="#6e7d96",
    accent="#1a65d6",
    accent_hover="#1454b8",
    accent_pressed="#0e4396",
    accent_soft="#d8e4ff",
    accent_text="#ffffff",
    success="#127453",
    success_soft="#ddf4ea",
    danger="#ba1a1a",
    danger_soft="#ffdad6",
    warning="#9a6300",
    shadow="rgba(16, 27, 45, 0.10)",
    selection="#d8e4ff",
    selection_text="#001c3b",
    tertiary="#5d59a8",
    tertiary_soft="#e5e1ff",
    warning_soft="#fff0d4",
    surface_container="#edf2fa",
    surface_container_high="#e4ecf7",
    surface_container_highest="#dce5f3",
)

DARK = Palette(
    name="dark",
    bg="#0d121b",
    bg_alt="#111723",
    surface="#1a2231",
    surface_alt="#141b27",
    surface_hover="#242e42",
    border="#2c374c",
    border_strong="#3e4c66",
    text="#e2e8f4",
    text_muted="#b2bfd4",
    text_faint="#7f8ea6",
    accent="#a8c7fa",
    accent_hover="#bfd6fc",
    accent_pressed="#8ab4f8",
    accent_soft="#174587",
    accent_text="#003063",
    success="#7adba9",
    success_soft="#15382c",
    danger="#ffb4ab",
    danger_soft="#5c191c",
    warning="#f0bf67",
    shadow="rgba(0, 0, 0, 0.48)",
    selection="#174587",
    selection_text="#d8e4ff",
    tertiary="#c8c2ff",
    tertiary_soft="#2d2776",
    warning_soft="#3b2d14",
    surface_container="#1a2231",
    surface_container_high="#222b3c",
    surface_container_highest="#2b3548",
)


def palette_for(mode: str) -> Palette:
    return DARK if mode == "dark" else LIGHT


def normalize_mode(value) -> str:
    """Return 'light', 'dark' or 'system' for any stored or requested value."""
    text = str(value or "").strip().lower()
    return text if text in {"light", "dark", "system"} else "system"


def system_mode() -> str:
    """Best-effort read of the operating system colour scheme."""
    hints = QGuiApplication.styleHints()
    scheme = getattr(hints, "colorScheme", None)
    if callable(scheme):
        try:
            if scheme() == Qt.ColorScheme.Dark:
                return "dark"
        except (AttributeError, TypeError):
            pass
    window = QGuiApplication.palette().color(QPalette.ColorRole.Window)
    return "dark" if window.lightness() < 128 else "light"


def current_mode() -> str:
    app = QApplication.instance()
    if app is None:
        return "light"
    return normalize_mode(app.property(MODE_KEY))


def resolved_mode(mode: str) -> str:
    mode = normalize_mode(mode)
    return system_mode() if mode == "system" else mode


def configure_application(app: QApplication) -> None:
    """Apply the shared font, style and high-DPI behaviour once at startup."""
    from .qt_labels import install_qt_labels

    install_qt_labels(app)
    app.setStyle("Fusion")
    font = QFont()
    font.setFamilies(list(FONT_FAMILIES))
    font.setPointSize(10)
    app.setFont(font)
    app.setAttribute(Qt.ApplicationAttribute.AA_UseHighDpiPixmaps, True)


def apply_theme(app: QApplication, mode: str = "system") -> Palette:
    """Switch the whole application to the requested mode and return tokens."""
    mode = normalize_mode(mode)
    palette = palette_for(resolved_mode(mode))
    app.setProperty(MODE_KEY, mode)
    app.setPalette(qt_palette(palette))
    app.setStyleSheet(build_stylesheet(palette))
    return palette


def qt_palette(p: Palette) -> QPalette:
    palette = QPalette()
    role = QPalette.ColorRole
    group = QPalette.ColorGroup
    palette.setColor(role.Window, QColor(p.bg))
    palette.setColor(role.WindowText, QColor(p.text))
    palette.setColor(role.Base, QColor(p.surface))
    palette.setColor(role.AlternateBase, QColor(p.surface_alt))
    palette.setColor(role.ToolTipBase, QColor(p.surface))
    palette.setColor(role.ToolTipText, QColor(p.text))
    palette.setColor(role.Text, QColor(p.text))
    palette.setColor(role.Button, QColor(p.surface))
    palette.setColor(role.ButtonText, QColor(p.text))
    palette.setColor(role.BrightText, QColor(p.danger))
    palette.setColor(role.Highlight, QColor(p.accent))
    palette.setColor(role.HighlightedText, QColor(p.selection_text))
    palette.setColor(role.Link, QColor(p.accent))
    palette.setColor(role.PlaceholderText, QColor(p.text_faint))
    palette.setColor(role.Light, QColor(p.surface_alt))
    palette.setColor(role.Midlight, QColor(p.border))
    palette.setColor(role.Mid, QColor(p.border_strong))
    palette.setColor(role.Dark, QColor(p.text_faint))
    palette.setColor(role.Shadow, QColor(0, 0, 0, 60))
    for disabled in (role.WindowText, role.Text, role.ButtonText):
        palette.setColor(group.Disabled, disabled, QColor(p.text_faint))
    return palette


_TEMPLATE = Template(
    """
* { outline: none; }
QWidget { color: $text; }
QMainWindow, QDialog { background: $bg; }
QWidget#page, QWidget#appRoot { background: $bg; }
QWidget#contentArea { background: $bg; }
QWidget#pageScroll { background: transparent; }

QLabel { color: $text; background: transparent; }
QLabel#pageTitle { font-size: 22px; font-weight: 700; color: $text; }
QLabel#pageSubtitle { color: $text_muted; font-size: 12px; }
QLabel#sectionTitle { font-size: 14px; font-weight: 700; color: $text; }
QLabel#heading { font-size: 24px; font-weight: 700; color: $text; }
QLabel#fieldLabel { font-weight: 600; color: $text_muted; font-size: 12px; }
QLabel#videoTitle { font-size: 15px; font-weight: 600; color: $text; }
QLabel#hint, QLabel#muted, QLabel#filePath, QLabel#recoveryHint { color: $text_muted; }
QLabel#heroTitle { font-size: 21px; font-weight: 700; color: $text; }
QLabel#heroSubtitle { font-size: 13px; color: $text_muted; }
QLabel#status { color: $text_muted; }
QLabel#status[state="error"] { color: $danger; }
QLabel#status[state="success"] { color: $success; }
QLabel#status[state="warning"] { color: $warning; }
QLabel#status[pill="true"] {
    background: $surface_container; border: 1px solid $border;
    border-radius: 14px; padding: 7px 14px; color: $text_muted;
}
QLabel#status[pill="true"][state="error"] {
    background: $danger_soft; border-color: $danger; color: $danger;
}
QLabel#status[pill="true"][state="success"] {
    background: $success_soft; border-color: $success; color: $success;
}
QLabel#badge, QLabel#headerBadge {
    color: $selection_text; background: $accent_soft; border-radius: 11px;
    padding: 4px 11px; font-size: 11px; font-weight: 600;
}
QLabel#badge[tone="success"] { color: $success; background: $success_soft; }
QLabel#badge[tone="danger"] { color: $danger; background: $danger_soft; }
QLabel#badge[tone="tertiary"] {
    color: $tertiary; background: $tertiary_soft; border-radius: 10px;
    padding: 2px 8px; font-size: 10px; font-weight: 700;
}
QLabel#countBadge {
    color: $text_muted; background: $surface_container_high; border-radius: 11px;
    padding: 2px 10px; font-size: 11px; font-weight: 600;
}
QLabel#capabilityPill {
    color: $text_muted; background: $surface; border: 1px solid $border;
    border-radius: 12px; padding: 3px 10px; font-size: 11px; font-weight: 500;
}
QLabel#emptyTitle { font-size: 15px; font-weight: 600; color: $text; }
QLabel#emptyBody { color: $text_muted; font-size: 12px; }

QFrame#card, QWidget#card {
    background: $surface; border: 1px solid $border; border-radius: 18px;
}
QFrame#cardFlat, QWidget#cardFlat {
    background: $surface_alt; border: 1px solid $border; border-radius: 16px;
}
QFrame#heroBanner {
    background: qlineargradient(
        x1: 0, y1: 0, x2: 1, y2: 1,
        stop: 0 $surface, stop: 0.7 $surface_container, stop: 1 $accent_soft
    );
    border: 1px solid $border; border-radius: 22px;
}
QFrame#composerShell {
    background: $surface; border: 1.5px solid $border_strong; border-radius: 22px;
}
QFrame#composerShell[focused="true"] {
    border: 1.5px solid $accent; background: $surface;
}
QFrame#clipboardBanner {
    background: $accent_soft; border: 1px solid $border; border-radius: 16px;
}
QLabel#clipboardText { color: $selection_text; font-weight: 600; }
QFrame#separator { background: $border; max-height: 1px; border: 0; }
QFrame#sidebar, QWidget#sidebar {
    background: $bg_alt; border: 0; border-right: 1px solid $border;
}
QFrame#sidebarFooterPill {
    background: $surface_container; border: 1px solid $border; border-radius: 16px;
}
QFrame#headerStatusPill {
    background: $surface; border: 1px solid $border; border-radius: 14px;
}
QLabel#brandEmblem { background: transparent; }
QLabel#brandTitle { font-size: 21px; font-weight: 700; color: $text; }
QLabel#brandSubtitle { font-size: 11px; color: $text_faint; }

QGroupBox {
    color: $text; background: $surface; border: 1px solid $border;
    border-radius: 18px; margin-top: 16px; padding: 18px 18px 16px 18px;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin; subcontrol-position: top left;
    left: 16px; padding: 0 8px; color: $text_muted; font-size: 12px;
}

QLineEdit, QPlainTextEdit, QTextEdit, QComboBox {
    color: $text; background: $surface; border: 1px solid $border_strong;
    border-radius: 12px; selection-background-color: $selection;
    selection-color: $selection_text;
}
QPlainTextEdit#composerInput {
    background: transparent; border: 0; border-radius: 12px;
    padding: 4px 4px; font-size: 13.5px;
    selection-background-color: $selection; selection-color: $selection_text;
}
QPlainTextEdit#composerInput:focus {
    background: transparent; border: 0;
}
QSpinBox, QDoubleSpinBox {
    color: $text; background: $surface; border: 1px solid $border_strong;
    border-radius: 12px; padding: 4px 6px 4px 10px; min-height: 24px;
    selection-background-color: $selection; selection-color: $selection_text;
}
QSpinBox::up-button, QDoubleSpinBox::up-button,
QSpinBox::down-button, QDoubleSpinBox::down-button {
    background: transparent; border: 0; width: 16px;
}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {
    image: none; border-left: 3px solid transparent; border-right: 3px solid transparent;
    border-bottom: 4px solid $text_muted; width: 0; height: 0;
}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {
    image: none; border-left: 3px solid transparent; border-right: 3px solid transparent;
    border-top: 4px solid $text_muted; width: 0; height: 0;
}
QLineEdit, QComboBox { padding: 7px 12px; }
QPlainTextEdit, QTextEdit { padding: 8px 12px; }
QTextBrowser {
    background: $surface_alt; border: 1px solid $border; border-radius: 14px;
    padding: 12px 14px;
}
QLineEdit:hover, QPlainTextEdit:hover, QComboBox:hover, QSpinBox:hover { border-color: $text_faint; }
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus {
    border: 1.5px solid $accent; background: $surface;
}
QPlainTextEdit#composerInput:hover, QPlainTextEdit#composerInput:focus {
    border: 0; background: transparent;
}
QLineEdit:read-only { color: $text_muted; background: $surface_alt; }
QLineEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled, QSpinBox:disabled {
    color: $text_faint; background: $bg_alt; border-color: $border;
}
QComboBox::drop-down { border: 0; width: 24px; }
QComboBox::down-arrow {
    image: url($arrow); width: 12px; height: 12px; margin-right: 8px;
}
QComboBox QAbstractItemView {
    background: $surface; color: $text; border: 1px solid $border_strong;
    border-radius: 12px; padding: 6px; outline: none;
    selection-background-color: $accent_soft; selection-color: $selection_text;
}
QComboBox QAbstractItemView::item { min-height: 28px; padding: 3px 10px; border-radius: 8px; }

QPushButton {
    color: $text; background: $surface; border: 1px solid $border_strong;
    border-radius: 15px; padding: 6px 15px; min-height: 24px; font-weight: 600;
}
QPushButton:hover { background: $surface_hover; border-color: $text_faint; }
QPushButton:pressed { background: $surface_container_highest; }
QPushButton:focus { border: 1.5px solid $accent; }
QPushButton:checked { background: $accent_soft; border-color: $accent; color: $selection_text; }
QPushButton#primary {
    color: $accent_text; background: $accent; border: 1px solid $accent;
    border-radius: 17px; padding: 7px 18px; font-weight: 700;
}
QPushButton#primary:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton#primary:pressed { background: $accent_pressed; border-color: $accent_pressed; }
QPushButton#primary:focus { border: 1.5px solid $accent_pressed; }
QPushButton#tonal, QPushButton#bulkAddButton, QPushButton#relocate {
    color: $selection_text; background: $accent_soft; border: 1px solid transparent;
    border-radius: 15px; padding: 6px 15px; font-weight: 600;
}
QPushButton#tonal:hover, QPushButton#bulkAddButton:hover, QPushButton#relocate:hover {
    background: $surface_container_highest; border-color: $border_strong;
}
QPushButton#chipButton, QPushButton#youtubeLoginButton, QPushButton#importTextButton, QPushButton#inspectWebMediaButton, QPushButton#copyPath {
    color: $text_muted; background: $surface_container; border: 1px solid $border;
    border-radius: 14px; padding: 5px 12px; font-size: 12px; font-weight: 600;
}
QPushButton#chipButton:hover, QPushButton#youtubeLoginButton:hover, QPushButton#importTextButton:hover, QPushButton#inspectWebMediaButton:hover, QPushButton#copyPath:hover {
    background: $surface_container_high; color: $text; border-color: $border_strong;
}
QPushButton#danger { color: $danger; background: $surface; border: 1px solid $border_strong; border-radius: 15px; }
QPushButton#danger:hover { background: $danger_soft; border-color: $danger; }
QPushButton#ghost {
    background: transparent; border: 1px solid transparent; color: $text_muted;
    border-radius: 14px;
}
QPushButton#ghost:hover { background: $surface_hover; color: $text; }
QPushButton:disabled, QPushButton#primary:disabled, QPushButton#tonal:disabled,
QPushButton#chipButton:disabled, QPushButton#bulkAddButton:disabled,
QPushButton#relocate:disabled, QPushButton#copyPath:disabled,
QPushButton#youtubeLoginButton:disabled, QPushButton#importTextButton:disabled,
QPushButton#inspectWebMediaButton:disabled, QPushButton#danger:disabled, QPushButton#ghost:disabled {
    color: $text_faint; background: $bg_alt; border-color: $border;
}

QToolButton {
    color: $text_muted; background: transparent; border: 1px solid transparent;
    border-radius: 12px; padding: 6px 8px;
}
QToolButton:hover { background: $surface_hover; color: $text; }
QToolButton:checked { background: $accent_soft; color: $selection_text; border-color: transparent; }
QToolButton#sidebarToggle {
    color: $text_muted; background: transparent; border: 1px solid transparent;
    border-radius: 10px; padding: 5px;
}
QToolButton#sidebarToggle:hover { background: $surface_container_high; color: $text; }
QToolButton#navButton {
    color: $text_muted; background: transparent; border: 1px solid transparent;
    border-radius: 18px; padding: 9px 12px; font-weight: 600;
    text-align: left;
}
QToolButton#navButton:hover { background: $surface_hover; color: $text; }
QToolButton#navButton:checked {
    background: $accent_soft; color: $selection_text; border: 1px solid transparent;
    font-weight: 700;
}
QToolButton#navButton:checked:hover { background: $accent_soft; }
QToolButton#navButton:focus { background: $surface_hover; border: 1px solid $border_strong; }
QToolButton#navButton[compact="true"] {
    padding: 8px 0; border-radius: 14px;
}

QTabWidget::pane { border: 0; background: transparent; }
QTabWidget::tab-bar { alignment: left; }
QTabBar::tab {
    background: transparent; color: $text_muted; padding: 8px 18px;
    border: 0; border-bottom: 2px solid transparent; margin-right: 4px;
}
QTabBar::tab:selected { color: $accent; border-bottom-color: $accent; font-weight: 600; }
QTabBar::tab:hover:!selected { color: $text; }

QTreeWidget#downloadTasks {
    background: $surface; border: 1px solid $border; border-radius: 14px;
}
QTreeWidget, QTreeView, QListWidget, QTableWidget {
    background: $surface; color: $text; border: 1px solid $border;
    border-radius: 14px; selection-background-color: $selection;
    selection-color: $selection_text; alternate-background-color: $surface_alt;
}
QTreeWidget::item, QTreeView::item, QListWidget::item { padding: 6px 8px; }
QTreeWidget::item:hover, QTreeView::item:hover, QListWidget::item:hover { background: $surface_hover; }
QTreeWidget::item:selected, QTreeView::item:selected, QListWidget::item:selected {
    background: $selection; color: $selection_text;
}
QTreeWidget#downloadTasks::item { min-height: 32px; }
QTreeWidget#downloadTasks::item:selected { background: $selection; color: $selection_text; }
QHeaderView::section {
    background: $surface_container; color: $text_muted; border: 0;
    border-bottom: 1px solid $border; padding: 8px 10px; font-weight: 600;
}
QTreeView::branch { background: transparent; }

QProgressBar {
    background: $surface_container_highest; border: 0; border-radius: 5px;
    min-height: 8px; max-height: 8px; text-align: center; color: $text_muted;
}
QProgressBar::chunk { background: $accent; border-radius: 5px; }

QCheckBox, QRadioButton { color: $text; spacing: 8px; background: transparent; }
QCheckBox::indicator, QRadioButton::indicator { width: 16px; height: 16px; }
QCheckBox::indicator {
    border: 1.5px solid $border_strong; border-radius: 5px; background: $surface;
}
QCheckBox::indicator:hover { border-color: $accent; }
QCheckBox::indicator:checked {
    background: $accent; border-color: $accent; image: url($check);
}
QRadioButton::indicator {
    border: 1.5px solid $border_strong; border-radius: 8px; background: $surface;
}
QRadioButton::indicator:checked { background: $accent; border: 4px solid $surface; }

QScrollArea { background: transparent; border: 0; }
QScrollBar:vertical { background: transparent; width: 9px; margin: 2px; }
QScrollBar::handle:vertical {
    background: $border_strong; border-radius: 4px; min-height: 28px;
}
QScrollBar::handle:vertical:hover { background: $text_faint; }
QScrollBar:horizontal { background: transparent; height: 9px; margin: 2px; }
QScrollBar::handle:horizontal {
    background: $border_strong; border-radius: 4px; min-width: 28px;
}
QScrollBar::handle:horizontal:hover { background: $text_faint; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QMenu {
    background: $surface; color: $text; border: 1px solid $border_strong;
    border-radius: 14px; padding: 6px;
}
QMenu::item { padding: 7px 24px 7px 12px; border-radius: 8px; }
QMenu::item:selected { background: $accent_soft; color: $selection_text; }
QMenu::item:disabled { color: $text_faint; }
QMenu::separator { height: 1px; background: $border; margin: 5px 8px; }

QToolTip {
    background: $surface; color: $text; border: 1px solid $border_strong;
    border-radius: 10px; padding: 6px 10px;
}
QStatusBar { background: $bg_alt; color: $text_muted; border-top: 1px solid $border; }
QStatusBar::item { border: 0; }
QSplitter::handle { background: transparent; }

QWidget#emptyState { background: transparent; }
QWidget#sidebarFooter { background: transparent; }
QFrame#divider { background: $border; max-height: 1px; border: 0; }
QScrollBar:vertical:disabled { background: transparent; }
"""
)


def build_stylesheet(palette: Palette) -> str:
    """Render the shared stylesheet for one palette."""
    values = {key: getattr(palette, key) for key in palette.__dataclass_fields__}
    values["arrow"] = arrow_asset(palette.text_muted)
    values["check"] = check_asset(palette.accent_text)
    css = _TEMPLATE.substitute(values)
    if not values["arrow"]:
        css = css.replace("image: url();", "image: none;")
    if not values["check"]:
        css = css.replace("image: url();", "image: none;")
    return css


def check_asset(color: str) -> str:
    """Cache a small tick mark used inside checked check boxes."""
    if QGuiApplication.instance() is None:
        return ""
    key = color.lstrip("#").lower()
    folder = Path(tempfile.gettempdir()) / "link-downloader-ui"
    target = folder / f"check-{key}.png"
    if target.exists():
        return target.as_posix()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        canvas = QPixmap(36, 36)
        canvas.fill(Qt.GlobalColor.transparent)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(color))
        pen.setWidthF(4.6)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPolyline([QPointF(8, 19), QPointF(15, 26), QPointF(28, 11)])
        painter.end()
        canvas.save(str(target))
    except (OSError, RuntimeError):
        return ""
    return target.as_posix()


def arrow_asset(color: str) -> str:
    """Draw a small chevron once per colour and return a QSS-friendly path.

    Qt's stylesheet engine cannot draw a triangle from borders, so the arrow is
    cached as a tiny PNG next to the temporary files instead of shipping art.
    """
    if QGuiApplication.instance() is None:
        return ""
    key = color.lstrip("#").lower()
    folder = Path(tempfile.gettempdir()) / "link-downloader-ui"
    target = folder / f"chevron-{key}.png"
    if target.exists():
        return target.as_posix()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        canvas = QPixmap(48, 48)
        canvas.fill(Qt.GlobalColor.transparent)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        pen = QPen(QColor(color))
        pen.setWidthF(4.0)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPolyline([QPointF(14, 19), QPointF(24, 29), QPointF(34, 19)])
        painter.end()
        canvas.save(str(target))
    except (OSError, RuntimeError):
        return ""
    return target.as_posix()
