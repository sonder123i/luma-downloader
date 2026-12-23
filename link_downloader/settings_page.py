"""Settings centre for appearance, download folder and desktop behaviour."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QStandardPaths, Qt, Signal
from PySide6.QtGui import QKeySequence
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QKeySequenceEdit,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from .about_dialog import AboutDialog
from .ui.components import Card
from .ui.gemini_workspace import SectionHeader
from .ui.icons import icon
from .ui.theme import LIGHT, palette_for, resolved_mode

THEME_CHOICES = (
    ("跟随系统", "system"),
    ("浅色", "light"),
    ("深色", "dark"),
)

VIDEO_OUTPUT_CHOICES = (
    ("视频", "video"),
    ("仅音频（MP3）", "audio"),
    ("仅封面", "cover"),
)
DEFAULT_VIDEO_OUTPUT = "video"


def default_download_dir() -> str:
    return QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)


class SettingsDialog(QDialog):
    """Modal settings page. Nothing is written until 保存 is pressed."""

    applied = Signal(dict)

    def __init__(self, store, parent=None, *, hotkey_supported=True, tray_available=True):
        super().__init__(parent)
        self.store = store
        self.setWindowTitle("设置中心")
        self.setMinimumSize(560, 520)
        self.resize(600, 600)
        self.hotkey_supported = hotkey_supported

        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 14)
        outer.setSpacing(12)

        title = QLabel("设置中心")
        title.setObjectName("pageTitle")
        outer.addWidget(title)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        holder = QWidget()
        holder.setObjectName("pageScroll")
        scroll.setWidget(holder)
        outer.addWidget(scroll, 1)
        body = QVBoxLayout(holder)
        body.setContentsMargins(0, 0, 8, 4)
        body.setSpacing(12)

        appearance = Card(holder, padding=18, spacing=10)
        appearance.add(SectionHeader("外观", "实时预览"))
        appearance_layout = appearance.body
        theme_row = QHBoxLayout()
        theme_label = QLabel("主题")
        theme_label.setObjectName("fieldLabel")
        self.theme = QComboBox()
        self.theme.setAccessibleName("主题")
        for label, value in THEME_CHOICES:
            self.theme.addItem(label, value)
        index = self.theme.findData(store.get("theme"))
        self.theme.setCurrentIndex(index if index >= 0 else 0)
        theme_row.addWidget(theme_label)
        theme_row.addStretch(1)
        theme_row.addWidget(self.theme)
        appearance_layout.addLayout(theme_row)
        note = QLabel("切换后立即预览；保存后下次启动沿用。")
        note.setObjectName("hint")
        appearance_layout.addWidget(note)
        body.addWidget(appearance)

        download = Card(holder, padding=18, spacing=10)
        download.add(SectionHeader("下载与默认目录"))
        download_layout = download.body
        folder_row = QHBoxLayout()
        self.directory = QLineEdit(store.get("default_download_dir") or default_download_dir())
        self.directory.setReadOnly(True)
        self.directory.setAccessibleName("默认下载目录")
        self.browse_button = QPushButton("选择…")
        self.browse_button.setObjectName("chipButton")
        self.browse_button.setIcon(icon("folder", LIGHT.text_muted, 15))
        self.reset_button = QPushButton("恢复默认")
        self.reset_button.setObjectName("ghost")
        folder_row.addWidget(self.directory, 1)
        folder_row.addWidget(self.browse_button)
        folder_row.addWidget(self.reset_button)
        download_layout.addWidget(QLabel("默认保存目录"))
        download_layout.addLayout(folder_row)

        video_folder_row = QHBoxLayout()
        self.video_directory = QLineEdit(store.get("video_download_dir") or "")
        self.video_directory.setReadOnly(True)
        self.video_directory.setAccessibleName("视频独立默认目录")
        self.video_directory.setPlaceholderText("跟随全局默认目录")
        self.video_browse_button = QPushButton("选择…")
        self.video_browse_button.setObjectName("chipButton")
        self.video_browse_button.setIcon(icon("folder", LIGHT.text_muted, 15))
        self.video_browse_button.setAccessibleName("浏览视频目录")
        self.video_reset_button = QPushButton("恢复跟随")
        self.video_reset_button.setObjectName("ghost")
        self.video_reset_button.setAccessibleName("恢复跟随全局目录")
        video_folder_row.addWidget(self.video_directory, 1)
        video_folder_row.addWidget(self.video_browse_button)
        video_folder_row.addWidget(self.video_reset_button)
        video_label = QLabel("视频独立默认目录（可选）")
        video_label.setObjectName("videoFieldLabel")
        download_layout.addWidget(video_label)
        download_layout.addLayout(video_folder_row)
        video_note = QLabel(
            "留空跟随全局；仅用于统一入口的本地媒体与视频页，不影响网盘和已入队任务。"
        )
        video_note.setObjectName("hint")
        download_layout.addWidget(video_note)

        pan_note = QLabel("工作台设置的网盘目录也适用于经典版。未单独设置时，网盘跟随默认目录。")
        pan_note.setObjectName("hint")
        pan_note.setWordWrap(True)
        download_layout.addWidget(pan_note)

        output_row = QHBoxLayout()
        output_label = QLabel("单视频默认输出")
        output_label.setObjectName("videoDefaultOutputLabel")
        self.video_default_output = QComboBox()
        self.video_default_output.setObjectName("videoDefaultOutputCombo")
        self.video_default_output.setAccessibleName("单视频默认输出")
        self.video_default_output.setMinimumWidth(180)
        for label, value in VIDEO_OUTPUT_CHOICES:
            self.video_default_output.addItem(label, value)
        selected = store.get("video_default_output") or DEFAULT_VIDEO_OUTPUT
        output_index = self.video_default_output.findData(selected)
        self.video_default_output.setCurrentIndex(output_index if output_index >= 0 else 0)
        output_row.addWidget(output_label)
        output_row.addStretch(1)
        output_row.addWidget(self.video_default_output)
        download_layout.addLayout(output_row)
        output_note = QLabel("仅用于统一入口的单视频默认输出；批量下载仍按视频处理。")
        output_note.setObjectName("hint")
        download_layout.addWidget(output_note)
        body.addWidget(download)

        behaviour = Card(holder, padding=18, spacing=10)
        behaviour.add(SectionHeader("桌面行为"))
        behaviour_layout = behaviour.body
        self.clipboard = QCheckBox("监听剪贴板中的链接，并在导入前询问")
        self.clipboard.setChecked(bool(store.get("clipboard_watch")))
        self.clipboard.setAccessibleName("剪贴板链接提示")
        self.tray = QCheckBox("关闭窗口时最小化到系统托盘")
        self.tray.setChecked(bool(store.get("minimize_to_tray")))
        self.tray.setAccessibleName("最小化到托盘")
        self.notify = QCheckBox("下载完成后发送桌面通知")
        self.notify.setChecked(bool(store.get("notify_on_complete")))
        self.notify.setAccessibleName("完成通知")
        behaviour_layout.addWidget(self.clipboard)
        clip_note = QLabel("剪贴板内容只在内存中判断，不会保存到磁盘。")
        clip_note.setObjectName("hint")
        behaviour_layout.addWidget(clip_note)
        behaviour_layout.addWidget(self.tray)
        behaviour_layout.addWidget(self.notify)

        hotkey_row = QHBoxLayout()
        self.hotkey_enabled = QCheckBox("全局快捷键唤出窗口")
        self.hotkey_enabled.setChecked(bool(store.get("hotkey_enabled")) and hotkey_supported)
        self.hotkey_enabled.setEnabled(hotkey_supported)
        self.hotkey_enabled.setAccessibleName("启用全局快捷键")
        self.hotkey_edit = QKeySequenceEdit(QKeySequence(store.get("hotkey")))
        self.hotkey_edit.setAccessibleName("全局快捷键组合")
        self.hotkey_edit.setEnabled(hotkey_supported)
        hotkey_row.addWidget(self.hotkey_enabled)
        hotkey_row.addWidget(self.hotkey_edit, 1)
        behaviour_layout.addLayout(hotkey_row)
        if not hotkey_supported:
            unsupported = QLabel("当前系统不支持全局快捷键。")
            unsupported.setObjectName("hint")
            behaviour_layout.addWidget(unsupported)
        if not tray_available:
            unavailable = QLabel("当前桌面没有可用的系统托盘。")
            unavailable.setObjectName("hint")
            behaviour_layout.addWidget(unavailable)
        body.addWidget(behaviour)

        about_row = QHBoxLayout()
        about_row.addStretch(1)
        self.about_button = QPushButton("关于与第三方声明")
        self.about_button.setObjectName("chipButton")
        about_row.addWidget(self.about_button)
        body.addLayout(about_row)
        body.addStretch(1)

        buttons = QHBoxLayout()
        self.error = QLabel()
        self.error.setObjectName("status")
        self.error.setProperty("pill", "true")
        self.error.setProperty("state", "error")
        self.error.hide()
        buttons.addWidget(self.error)
        buttons.addStretch(1)
        self.cancel_button = QPushButton("取消")
        self.cancel_button.setObjectName("ghost")
        self.cancel_button.setMinimumWidth(88)
        self.save_button = QPushButton("保存")
        self.save_button.setObjectName("primary")
        self.save_button.setMinimumWidth(96)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.save_button)
        outer.addLayout(buttons)

        self.browse_button.clicked.connect(self.choose_directory)
        self.reset_button.clicked.connect(self.reset_directory)
        self.video_browse_button.clicked.connect(self.choose_video_directory)
        self.video_reset_button.clicked.connect(self.reset_video_directory)
        self.about_button.clicked.connect(self.show_about)
        self.save_button.clicked.connect(self.save)
        self.cancel_button.clicked.connect(self.reject)
        self.theme.currentIndexChanged.connect(self.preview_theme)

    def choose_directory(self):
        folder = QFileDialog.getExistingDirectory(self, "选择默认下载目录", self.directory.text())
        if folder:
            self.directory.setText(folder)

    def reset_directory(self):
        self.directory.setText(default_download_dir())

    def choose_video_directory(self):
        initial = self.video_directory.text() or self.directory.text()
        folder = QFileDialog.getExistingDirectory(self, "选择视频独立默认目录", initial)
        if folder:
            self.video_directory.setText(folder)

    def reset_video_directory(self):
        """Clearing the field makes local media and videos follow the global folder."""
        self.video_directory.clear()

    def preview_theme(self):
        """Preview the chosen theme on this dialog only until it is saved."""
        palette = palette_for(resolved_mode(self.theme.currentData()))
        self.browse_button.setIcon(icon("folder", palette.text_muted, 15))
        self.video_browse_button.setIcon(icon("folder", palette.text_muted, 15))
        window = self.parent()
        handler = getattr(window, "preview_theme", None)
        if callable(handler):
            handler(self.theme.currentData())

    def values(self) -> dict:
        sequence = self.hotkey_edit.keySequence().toString() or self.store.get("hotkey")
        return {
            "theme": self.theme.currentData(),
            "default_download_dir": self.directory.text().strip(),
            "video_download_dir": self.video_directory.text().strip(),
            "video_default_output": self.video_default_output.currentData(),
            "clipboard_watch": self.clipboard.isChecked(),
            "minimize_to_tray": self.tray.isChecked(),
            "notify_on_complete": self.notify.isChecked(),
            "hotkey_enabled": self.hotkey_enabled.isChecked() and self.hotkey_supported,
            "hotkey": sequence,
        }

    def save(self):
        values = self.values()
        directory = values["default_download_dir"]
        if directory:
            folder = Path(directory)
            if not folder.is_absolute() or not folder.is_dir():
                self.show_error("请选择已存在的绝对目录，默认下载目录不能是文件。")
                return
        video = values["video_download_dir"]
        if video:
            folder = Path(video)
            if not folder.is_absolute() or not folder.is_dir():
                self.show_error("视频独立目录请选择已存在的绝对目录；留空则跟随全局。")
                return
        self.store.update(values)
        self.applied.emit(values)
        self.accept()

    def show_error(self, message: str):
        self.error.setText(message)
        self.error.setVisible(bool(message))

    def show_about(self):
        AboutDialog(self).exec()
