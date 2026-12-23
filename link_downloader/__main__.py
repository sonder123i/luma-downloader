"""Windows desktop download client for video and cloud shares."""

import argparse
import sys

from PySide6.QtCore import QStandardPaths, Qt
from PySide6.QtGui import QCloseEvent, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .brand import DISPLAY_NAME, RELEASE_LABEL, VERSION, configure_brand
from .diagnostics import run_with_recovery
from .clipboard_watch import ClipboardWatcher
from .download_job import DownloadJob
from .preview_service import PreviewService, presentation
from .media_binding import BoundCard
from .download_queue import DownloadQueue, STATUSES
from .history_bridge import HistoryBridge, reopen_url_for
from . import queue_privacy
from .hotkey import GlobalHotkey
from .history_page import HistoryPage
from .link_page import LinkPage
from .onboarding import OnboardingDialog
from .pan_page import PanPage
from .pan_engine import engine_events
from .settings import SettingsStore, valid_download_dir
from .settings_page import SettingsDialog, default_download_dir
from .storage import PAN_STORAGE_ERROR
from .tray import TrayIcon
from .ui import theme as theme_module
from .ui.components import Card, PageHeader, SideBar
from .ui.gemini_workspace import SectionHeader
from .ui.icons import icon
from .ui.media_card_format import format_size
from .video_queue import VideoQueue

PAGES = (
    ("link", "统一入口", "粘贴混合链接，逐条解析后加入下载队列"),
    ("video", "视频下载", "单个链接的清晰度、格式与保存位置"),
    ("cloud", "网盘下载", "百度、夸克、123 云盘与 Mega 分享"),
    ("queue", "下载队列", "进行中的任务、进度与暂停控制"),
    ("history", "历史记录", "解析过的链接与下载完成的文件"),
)


class VideoWindow(QMainWindow):
    def __init__(self, settings=None):
        super().__init__()
        self.setWindowTitle(DISPLAY_NAME)
        self.setMinimumSize(940, 620)
        self.resize(1200, 880)
        self.settings = settings if settings is not None else SettingsStore(parent=self)
        self.inspected_url = None
        self.inspected_source = None
        self.preview_task = None
        self.closing = False
        self.close_error = ""
        self.job = DownloadJob(self)
        self.previews = PreviewService(self.job)
        self.preview_revision = 0
        self.job.completed.connect(self.show_outcome)
        self.compact_sidebar = False

        default_folder = self.settings.download_dir(
            QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DownloadLocation)
        )
        self.default_folder = default_folder
        self.pan_folder = valid_download_dir(self.settings.get("pan_download_dir")) or default_folder
        self.video_folder = self.settings.get("video_download_dir") or default_folder

        root = QWidget()
        root.setObjectName("appRoot")
        self.setCentralWidget(root)
        shell = QHBoxLayout(root)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        self.sidebar = SideBar(
            [(glyph, label) for glyph, label, _hint in PAGES],
            version=f"版本 {VERSION} · {RELEASE_LABEL}",
        )
        shell.addWidget(self.sidebar)

        content = QWidget()
        content.setObjectName("contentArea")
        shell.addWidget(content, 1)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(24, 18, 24, 14)
        layout.setSpacing(12)

        self.header = PageHeader(PAGES[0][1], PAGES[0][2])
        self.header_shortcut = QLabel(f"Ctrl+1 · {PAGES[0][1]}")
        self.header_shortcut.setObjectName("headerBadge")
        self.header_shortcut.setSizePolicy(
            self.header_shortcut.sizePolicy().horizontalPolicy(),
            self.header_shortcut.sizePolicy().Policy.Fixed,
        )
        self.header.add_action(self.header_shortcut)
        layout.addWidget(self.header)

        tabs = QTabWidget()
        tabs.setDocumentMode(True)
        tabs.tabBar().hide()
        layout.addWidget(tabs, 1)

        video_page = QWidget()
        self.pan = PanPage(self.pan_folder)
        self.pan_task_states = {}
        # Connected before DownloadQueue so the previous status is still
        # readable from its rows when the engine event arrives.
        engine_events(self.pan.engine).connect(self.notify_pan_event)
        self.pan.engine.stopped.connect(self.pan_finished)
        self.video_queue = VideoQueue(self.pan.engine.data_dir.parent, self)
        self.video_queue.changed.connect(self.show_video_task)
        self.video_queue.storage_error.connect(self.video_storage_error)
        self.video_queue.idle.connect(self.finish_close)
        self.history = HistoryBridge(self.pan.engine.data_dir.parent / "history.sqlite3", self)
        self.queue = DownloadQueue(
            self.video_queue, self.pan.engine, history=self.history
        )
        self.pan.added.connect(lambda tasks: self.queue.load_pan_tasks(tasks, ""))
        self.pan.added.connect(self.bind_pan_tasks)
        self.pan.share_parsed.connect(self.record_pan_share)
        self.link_page = LinkPage(
            self.video_queue, self.pan, self.history, self, download_dir=self.video_folder
        )
        self.link_page.default_output = self.settings.get("video_default_output")
        self.link_page.job.completed.connect(lambda _outcome: self.finish_close())
        self.history_page = HistoryPage(self.history, self)
        self.history_page.clear_covers.clicked.connect(self.clear_cover_cache)
        self.history.failed.connect(self.history_failure)
        if self.history.error:
            self.queue.show_notice(self.history.error, error=True)
        self.pan_history_id = None
        self.history_id = None
        tabs.addTab(self.link_page, "统一入口")
        tabs.addTab(video_page, "视频下载")
        tabs.addTab(self.pan, "网盘下载")
        queue_index = tabs.addTab(self.queue, "下载队列")
        tabs.addTab(self.history_page, "历史记录")
        tabs.currentChanged.connect(lambda index: self.pan.ensure_started() if index == queue_index else None)
        tabs.currentChanged.connect(self.page_changed)
        self.link_page.pan_requested.connect(self.open_pan_candidate)
        self.history_page.reopen.connect(self.reopen_history)
        self.tabs = tabs
        self.sidebar.navigate.connect(tabs.setCurrentIndex)
        self.sidebar.themeRequested.connect(self.toggle_theme)
        self.sidebar.settingsRequested.connect(self.open_settings)
        self.sidebar.compactToggled.connect(self._sync_sidebar_compact)
        self.page_shortcuts = []
        for index in range(len(PAGES)):
            shortcut = QShortcut(QKeySequence(f"Ctrl+{index + 1}"), self)
            shortcut.activated.connect(lambda i=index: self.tabs.setCurrentIndex(i))
            self.page_shortcuts.append(shortcut)
        page_layout = QVBoxLayout(video_page)
        page_layout.setContentsMargins(0, 0, 0, 0)
        page_layout.setSpacing(0)
        self.video_scroll = QScrollArea()
        self.video_scroll.setWidgetResizable(True)
        self.video_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.video_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.video_scroll.viewport().setAutoFillBackground(False)
        video_holder = QWidget()
        video_holder.setObjectName("pageScroll")
        self.video_scroll.setWidget(video_holder)
        page_layout.addWidget(self.video_scroll)
        layout = QVBoxLayout(video_holder)
        layout.setContentsMargins(0, 0, 2, 0)
        layout.setSpacing(16)

        form = self.add_card(layout, "链接解析")
        self.url = QLineEdit()
        self.url.setPlaceholderText("https://…")
        self.url.setClearButtonEnabled(True)
        self.url.setAccessibleName("视频链接")
        self.inspect_button = QPushButton("解析链接")
        self.inspect_button.setObjectName("tonal")
        self.inspect_button.setIcon(icon("search", "#001c3b", 16, disabled="#6e7d96"))
        form.addWidget(self.field_label("视频链接", self.url))
        form.addLayout(self.input_row(self.url, self.inspect_button))

        self.title = QLabel()
        self.title.setObjectName("videoTitle")
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setWordWrap(True)
        self.title.hide()
        form.addWidget(self.title)
        self.preview_strip = BoundCard("detail", self.previews, self.history)
        form.addWidget(self.preview_strip)

        self.quality = QComboBox()
        self.quality.currentIndexChanged.connect(
            lambda: self.preview_strip.quality_changed(self.quality.currentData()))
        self.quality.setAccessibleName("清晰度")
        self.quality.addItem("解析后可选")
        form.addWidget(self.field_label("清晰度", self.quality))
        form.addWidget(self.quality)

        self.directory = QLineEdit(self.video_folder)
        self.directory.setReadOnly(True)
        self.directory.setAccessibleName("保存到")
        self.browse_button = QPushButton("选择目录")
        self.browse_button.setObjectName("chipButton")
        self.browse_button.setIcon(icon("folder", "#445269", 16, disabled="#6e7d96"))
        form.addWidget(self.field_label("保存到", self.directory))
        form.addLayout(self.input_row(self.directory, self.browse_button))

        progress = self.add_card(layout, "传输状态")
        self.status = QLabel()
        self.status.setObjectName("status")
        self.status.setProperty("pill", "true")
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        progress.addWidget(self.status)

        self.bar = QProgressBar()
        self.bar.setTextVisible(False)
        self.bar.setAccessibleName("下载进度")
        progress.addWidget(self.bar)

        self.path = QLabel()
        self.path.setTextFormat(Qt.TextFormat.PlainText)
        self.path.setObjectName("filePath")
        self.path.setWordWrap(True)
        self.path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.path.hide()
        progress.addWidget(self.path)

        actions = QHBoxLayout()
        actions.setSpacing(10)
        actions.addStretch()
        self.cancel_button = QPushButton("取消")
        self.cancel_button.setObjectName("ghost")
        self.cancel_button.setIcon(icon("close", "#5a6b82", 15, disabled="#8695a9"))
        actions.addWidget(self.cancel_button)
        self.download_button = QPushButton("开始下载")
        self.download_button.setObjectName("primary")
        self.download_button.setIcon(icon("download", "#ffffff", 15, disabled="#8695a9"))
        actions.addWidget(self.download_button)
        layout.addLayout(actions)

        hints = self.add_card(layout, "提示")
        for text in (
            "一次粘贴多条链接时，用左侧的“统一入口”更快。",
            "解析后可切换仅音频、仅封面、仅字幕或视频片段。",
            "关闭窗口默认收进托盘，下载与通知继续工作。",
        ):
            line = QLabel(text)
            line.setObjectName("hint")
            line.setWordWrap(True)
            hints.addWidget(line)
        layout.addStretch()

        self.url.textChanged.connect(self.link_changed)
        self.url.returnPressed.connect(self.inspect)
        self.inspect_button.clicked.connect(self.inspect)
        self.browse_button.clicked.connect(self.choose_directory)
        self.preview_strip.targets = {"enqueue": self.download_button}
        self.download_button.clicked.connect(self.download)
        self.cancel_button.clicked.connect(self.cancel)
        self.theme_mode = theme_module.normalize_mode(self.settings.get("theme"))
        self.palette = theme_module.palette_for(theme_module.resolved_mode(self.theme_mode))
        self.apply_palette(self.palette, mode=self.theme_mode)
        self.page_changed(0)
        self.link_changed()
        self.setup_desktop()
        self.url.setFocus()

    # ----- appearance -------------------------------------------------
    def apply_palette(self, palette, *, mode=None):
        """Repaint the window with the given palette, keeping old attributes."""
        self.palette = palette
        if mode is not None:
            self.theme_mode = theme_module.normalize_mode(mode)
        self.setPalette(theme_module.qt_palette(palette))
        self.setStyleSheet(theme_module.build_stylesheet(palette))
        self.sidebar.set_theme_mode(
            self.theme_mode, theme_module.resolved_mode(self.theme_mode)
        )
        for page in (self.link_page, self.pan, self.queue, self.history_page):
            hook = getattr(page, "apply_palette", None)
            if callable(hook):
                hook(palette)
        self.set_button_icons(palette)
        for card in self.findChildren(BoundCard):
            card.refresh(palette)
            card.sync_buttons()

    def set_button_icons(self, palette):
        self.inspect_button.setIcon(icon("search", palette.selection_text, 16, disabled=palette.text_faint))
        self.browse_button.setIcon(icon("folder", palette.text_muted, 16, disabled=palette.text_faint))
        self.cancel_button.setIcon(icon("close", palette.text_muted, 15, disabled=palette.text_faint))
        self.download_button.setIcon(icon("download", palette.accent_text, 15, disabled=palette.text_faint))

    def toggle_theme(self):
        target = "light" if theme_module.resolved_mode(self.theme_mode) == "dark" else "dark"
        self.apply_palette(theme_module.palette_for(target), mode=target)
        self.settings.set("theme", target)
        app = QApplication.instance()
        if app is not None:
            theme_module.apply_theme(app, target)
            # The window owns its own copy so tests and previews stay isolated.
            self.setStyleSheet(theme_module.build_stylesheet(self.palette))

    # ----- desktop integration ---------------------------------------
    def setup_desktop(self):
        """Wire tray, clipboard watcher and global hotkey after the theme."""
        self.quitting = False
        self.watcher = ClipboardWatcher(self)
        self.watcher.found.connect(self.link_page.offer_clipboard)
        self.watcher.set_enabled(bool(self.settings.get("clipboard_watch")))

        self.tray = None
        self.tray_available = TrayIcon.available()
        if self.tray_available:
            self.tray = TrayIcon(self)
            self.tray.showRequested.connect(self.show_window)
            self.tray.settingsRequested.connect(self.open_settings)
            self.tray.quitRequested.connect(self.quit_app)
            self.tray.show()

        self.hotkey = GlobalHotkey(self.settings.get("hotkey"), self)
        self.hotkey.activated.connect(self.show_window)
        self.hotkey_error = ""
        if self.settings.get("hotkey_enabled") and not self.hotkey.register(
            self.settings.get("hotkey")
        ):
            self.hotkey_error = self.hotkey.error

        self.completed_tasks = {
            ("video", task.get("id"))
            for task in self.video_queue.tasks.values()
            if task.get("status") == "completed"
        }
        self.video_queue.changed.connect(self.notify_video_task)

    def show_window(self):
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()
        self.link_page.text.setFocus()

    def quit_app(self):
        self.quitting = True
        self.close()

    def notify_video_task(self, task):
        if task.get("status") != "completed":
            return
        task_id = task.get("id")
        if not task_id:
            return
        key = ("video", task_id)
        if key in self.completed_tasks:
            return
        self.completed_tasks.add(key)
        self.deliver_completion(str(task.get("name") or "视频任务"))

    def notify_pan_event(self, name, data):
        """Announce a live pan task only when it enters completed this session.

        Uses the engine events DownloadQueue already consumes; initial task
        snapshots and a restart with completed tasks never produce a popup.
        """
        if not isinstance(data, dict):
            return
        if name == "tasks":
            updates = data.get("updated") or []
        elif name == "progress":
            updates = data.get("items") or []
        else:
            return
        for task in updates:
            if not isinstance(task, dict) or task.get("provider") == "video":
                continue
            task_id = task.get("id")
            status = task.get("status")
            if not task_id or not status:
                continue
            key = ("pan", task_id)
            before = self.pan_task_states.get(task_id)
            if before is None:
                record = self.queue.rows.get(key) if hasattr(self, "queue") else None
                before = record[0].get("status") if record else None
            self.pan_task_states[task_id] = status
            if status != "completed" or key in self.completed_tasks:
                continue
            if before not in {"queued", "running", "paused", "cancelling"}:
                continue
            self.completed_tasks.add(key)
            self.deliver_completion(str(task.get("name") or "网盘任务"))

    def deliver_completion(self, name):
        if self.tray is not None and self.settings.get("notify_on_complete"):
            self.tray.notify("下载完成", name)

    def open_settings(self):
        dialog = SettingsDialog(
            self.settings,
            self,
            hotkey_supported=GlobalHotkey.supported(),
            tray_available=self.tray_available,
        )
        dialog.applied.connect(self.apply_settings)
        dialog.exec()

    def preview_theme(self, mode):
        self.apply_palette(
            theme_module.palette_for(theme_module.resolved_mode(mode)), mode=mode
        )
        app = QApplication.instance()
        if app is not None:
            theme_module.apply_theme(app, mode)

    def apply_settings(self, values):
        mode = values.get("theme") or self.theme_mode
        self.preview_theme(mode)
        self.watcher.set_enabled(bool(values.get("clipboard_watch")))
        if values.get("hotkey_enabled"):
            if not self.hotkey.register(values.get("hotkey")):
                self.queue.show_notice(self.hotkey.error, error=True)
        else:
            self.hotkey.unregister()
        folder = values.get("default_download_dir") or default_download_dir()
        pan_folder = valid_download_dir(self.settings.get("pan_download_dir")) or folder
        previous_pan = self.pan_folder if isinstance(self.pan_folder, str) else self.default_folder
        if pan_folder != previous_pan and not self.pan.engine.set_download_dir(pan_folder):
            self.statusBar().showMessage(
                "新目录已保存。使用引擎默认目录的任务将在重启应用后使用新目录，现有下载不受影响。", 12000
            )
        video_folder = values.get("video_download_dir") or folder
        for field in (self.directory, self.link_page.directory):
            if not field.text() or field.text() == self.video_folder:
                field.setText(video_folder)
        if not self.pan.directory.text() or self.pan.directory.text() == previous_pan:
            self.pan.directory.setText(pan_folder)
        self.pan_folder = pan_folder
        self.video_folder = video_folder
        if "video_default_output" in values:
            self.link_page.default_output = values["video_default_output"]
        self.default_folder = folder
        self.update_controls()
        self.link_page.update_controls()

    def _sync_sidebar_compact(self, compact):
        self.compact_sidebar = compact

    def page_changed(self, index):
        if not 0 <= index < len(PAGES):
            return
        glyph, title, subtitle = PAGES[index]
        self.header.title.setText(title)
        self.header.set_subtitle(subtitle)
        self.header_shortcut.setText(f"Ctrl+{index + 1} · {title}")
        self.sidebar.set_current(index)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.sidebar.has_manual_override():
            return
        compact = self.width() < 1000
        if compact != self.compact_sidebar:
            self.compact_sidebar = compact
            self.sidebar.set_compact(compact)

    # ----- helpers ----------------------------------------------------
    @staticmethod
    def add_card(parent, title=""):
        card = Card(padding=18, spacing=10)
        parent.addWidget(card)
        if title:
            card.add(SectionHeader(title))
        return card.body

    @staticmethod
    def field_label(text, widget):
        label = QLabel(text)
        label.setObjectName("fieldLabel")
        label.setBuddy(widget)
        return label

    @staticmethod
    def input_row(field, button):
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(field, 1)
        row.addWidget(button)
        return row

    def show_status(self, message, *, state="", percent=0, path=None):
        self.status.setProperty("state", state)
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.status.setText(message)
        self.bar.setRange(0, 0 if percent is None else 100)
        if percent is not None:
            self.bar.setValue(percent)
        self.bar.setVisible(percent is None or bool(percent) or self.job.active)
        self.path.setText(path or "")
        self.path.setToolTip(path or "")
        self.path.setVisible(bool(path))

    def update_controls(self):
        idle = not self.job.active
        parsed = (self.inspected_source or self.inspected_url) == self.url.text().strip()
        self.url.setEnabled(idle)
        self.inspect_button.setEnabled(idle and bool(self.url.text().strip()))
        self.quality.setEnabled(idle and parsed)
        self.browse_button.setEnabled(idle)
        self.download_button.setEnabled(idle and parsed and bool(self.directory.text()) and self.video_queue.writable)
        self.preview_strip.sync_buttons()
        task = self.video_queue.tasks.get(self.preview_task, {})
        self.cancel_button.setEnabled(not idle or task.get("status") in {"queued", "running"})

    def clear_cover_cache(self):
        usage = self.link_page.preview_strip.media.cover_usage()
        if usage is None:
            question = (
                "当前无法统计封面缓存容量，清理将作用于会话预览与本地封面。"
                "历史记录、登录状态和下载文件都会保留。是否继续？"
            )
        else:
            memory, files, size = usage
            question = (
                f"会话预览中有 {memory} 张封面，本地封面缓存有 {files} 个文件（{format_size(size)}）。"
                "清理只作用于会话预览与本地封面；历史记录、登录状态和下载文件都会保留。是否继续？"
            )
        answer = QMessageBox.question(
            self, "清除封面缓存", question,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            self.history_page.notice.setText("已取消清除封面缓存。")
            return
        cleared = self.link_page.clear_private_artwork()
        self.history_page.notice.setText("封面缓存已清除，下载文件不受影响。" if cleared else
                                         "部分封面缓存无法清除，请检查目录权限。")

    def link_changed(self):
        self.public_cover = False
        self.preview_strip.bind_result()
        self.previews.clear()
        self.inspected_url = None
        self.inspected_source = None
        self.preview_task = None
        self.history_id = None
        self.title.clear()
        self.title.hide()
        self.quality.clear()
        self.quality.addItem("解析后可选")
        if self.video_queue.error:
            self.show_status(self.video_queue.error, state="error")
        else:
            self.show_status("粘贴视频链接后，点击解析链接。")
        self.update_controls()

    def choose_directory(self):
        folder = QFileDialog.getExistingDirectory(self, "选择视频保存目录", self.directory.text())
        if folder:
            self.directory.setText(folder)
            self.update_controls()

    def inspect(self):
        if not self.inspect_button.isEnabled():
            return
        self.link_changed()
        self.job.start("inspect", self.url.text().strip())
        self.show_status("正在解析视频…", percent=None)
        self.update_controls()

    def download(self):
        if not self.download_button.isEnabled():
            return
        task = self.video_queue.enqueue(url=self.inspected_source or self.inspected_url, name=self.title.text(),
                                        directory=self.directory.text(), height=self.quality.currentData())
        if task is not None:
            if self.history_id:
                self.history.bind(self.history_id, task["id"])
            card = self.preview_strip
            card.media.remember("task", task["id"], card.item, card.key, self.previews, self.public_cover)
            self.preview_task = task["id"]
            self.show_video_task(task)
        else:
            self.show_status(self.video_queue.error, state="error")

    def cancel(self):
        if self.job.active:
            self.job.cancel()
            self.cancel_button.setEnabled(False)
            self.show_status("正在取消…", percent=None)
        elif self.preview_task is not None:
            self.video_queue.cancel(self.preview_task)

    def show_video_task(self, task):
        if task["id"] != self.preview_task:
            return
        status = task["status"]
        message = task.get("error") or task.get("phase") or STATUSES[status]
        percent = task.get("percent")
        if status == "running" and percent is not None:
            message = f"{message.removesuffix('…')} {percent}%"
        if status == "queued":
            message = "已加入下载队列。"
        elif status == "completed":
            message = "下载完成。"
        if self.video_queue.error:
            message = f"{message} {self.video_queue.error}"
        state = "error" if self.video_queue.error or status == "failed" else "success" if status == "completed" else ""
        self.show_status(message, state=state, percent=percent, path=task.get("filePath"))
        self.update_controls()

    def show_outcome(self, outcome):
        kind = outcome["kind"]
        leftovers = outcome.get("cleanup_path")
        if kind == "cancelled":
            self.show_status("已取消解析。", path=leftovers)
        elif kind == "error":
            self.show_status(outcome["text"], state="error", path=leftovers)
        else:
            self.inspected_source = self.url.text().strip()
            self.inspected_url = queue_privacy.stored_url(self.inspected_source)
            self.history_id = self.history.record_parsed(
                "video",
                reopen_url_for("video", self.inspected_url),
                outcome["title"],
            )
            self.preview_revision += 1
            card = self.preview_strip
            self.public_cover = outcome.get("public_cover") is True
            card.bind_result(presentation(outcome, self.preview_revision), outcome.get("cover_key", ""),
                             outcome.get("sizes"))
            card.media.remember("history", self.history_id, card.item, card.key, self.previews, self.public_cover)
            self.title.setText(outcome["title"])
            self.title.hide()
            self.quality.clear()
            heights = outcome["heights"]
            self.quality.addItem("自动选择最佳清晰度" if heights else "自动选择（未提供分辨率）")
            for height in heights:
                self.quality.addItem(f"{height}p", height)
            if self.video_queue.error:
                self.show_status(self.video_queue.error, state="error")
            else:
                self.show_status("解析完成，可以下载。", state="success")
        if leftovers:
            self.status.setText(f"{self.status.text()} 临时目录未能清理：{leftovers}")
        self.update_controls()
        self.finish_close()

    def finish_close(self):
        if (self.closing and not self.job.active and not self.link_page.job.active
                and self.video_queue.current is None and not self.pan.engine.running):
            if self.close_error:
                message, self.close_error = self.close_error, ""
                QMessageBox.warning(self, "任务记录未保存", message)
            self.close()

    def record_pan_share(self, source, url, title):
        if source == "pikpak":
            self.pan_history_id = None
            return
        self.pan_history_id = self.history.record_parsed(
            source, reopen_url_for(source, url), title
        )

    def history_failure(self, message):
        if message:
            self.queue.show_notice(message, error=True)

    def bind_pan_tasks(self, tasks):
        if not self.pan_history_id:
            return
        for task in tasks or []:
            if isinstance(task, dict):
                self.history.bind(self.pan_history_id, task.get("id"))

    def open_pan_candidate(self, source, url, password):
        if source=="telegram":
            self.tabs.setCurrentWidget(self.queue)
            self.queue.open_telegram(url)
            return
        self.tabs.setCurrentWidget(self.pan)
        self.pan.load_candidate(source, url, password)

    def reopen_history(self, source, url):
        if source == "video":
            self.tabs.setCurrentWidget(self.link_page)
            self.link_page.open_url(source, url)
        elif source == "mega":
            # History never carries a decryption key: hand over the locator and
            # an empty key so the cloud page must ask for the key again.
            self.tabs.setCurrentWidget(self.pan)
            self.pan.load_candidate(source, url, "", from_history=True)
        else:
            self.tabs.setCurrentWidget(self.pan)
            self.pan.load_candidate(source, url)

    def pan_finished(self, message):
        if self.closing and message == PAN_STORAGE_ERROR:
            self.close_error = message
        self.finish_close()

    def video_storage_error(self, message):
        if self.closing and message:
            self.close_error = message

    def closeEvent(self, event: QCloseEvent):
        if (self.tray is not None and not self.quitting
                and self.settings.get("minimize_to_tray")):
            self.hide()
            if not getattr(self, "tray_hint_shown", False):
                self.tray_hint_shown = True
                self.tray.notify(
                    f"{DISPLAY_NAME} 仍在运行", "窗口已收进托盘，右键托盘图标可以退出。"
                )
            event.ignore()
            return
        self.previews.clear()
        if (self.job.active or self.link_page.job.active
                or self.video_queue.current is not None or self.pan.engine.running):
            self.closing = True
            event.ignore()
            if self.job.active:
                self.cancel()
            self.link_page.shutdown()
            self.video_queue.shutdown()
            self.pan.shutdown()
        else:
            self.link_page.shutdown()
            self.video_queue.shutdown()
            self.pan.shutdown()
            self.history.close()
            self.hotkey.unregister()
            if self.tray is not None:
                self.tray.hide()
            event.accept()


ENTRY_DESCRIPTION = (
    "Luma Downloader · 微光下载器：默认启动 Luma 微光工作台（Qt 6 QML），"
    "传入 --classic 打开经典五页 QWidget 界面。"
)


def entry_parser():
    """Parse only the entry selector; every other flag belongs to the UI."""
    parser = argparse.ArgumentParser(
        prog="link_downloader",
        description=ENTRY_DESCRIPTION,
        epilog="不传参数或传 --next-ui 启动工作台（工作台另有 --data-dir、--grab 等参数）；"
               "传 --classic 打开经典五页界面。",
        add_help=False,
        allow_abbrev=False,
    )
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--classic",
        action="store_true",
        help="打开经典五页 QWidget 界面（备用入口）",
    )
    group.add_argument(
        "--next-ui",
        action="store_true",
        help="显式选择 Luma 微光工作台（默认，兼容旧启动脚本的别名）",
    )
    return parser


def _redact_stderr_text(text: str) -> str:
    """Keep startup failure diagnostics readable without leaking URLs or secrets."""
    from .logsafe import redact
    return redact(text)


def main():
    parser = entry_parser()
    options, remaining = parser.parse_known_args(sys.argv[1:])
    if not options.classic:
        # Default entry is the Luma workbench; --next-ui stays as an explicit
        # compatibility alias and its other flags pass through untouched.
        from .next_ui.app import run_next_ui
        try:
            code = run_next_ui(remaining)
        except Exception as error:  # noqa: BLE001 - keep the cause visible on stderr
            import sys as _sys
            import traceback
            print(f"Luma 微光工作台启动失败：{_redact_stderr_text(str(error))}", file=sys.stderr)
            print(_redact_stderr_text(traceback.format_exc()), file=_sys.stderr, end="")
            raise SystemExit(1)
        raise SystemExit(code)
    if "-h" in remaining or "--help" in remaining:
        parser.print_help()
        raise SystemExit(0)
    classic_argv = [sys.argv[0], *(arg for arg in remaining if arg != "--classic")]
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(classic_argv)
    configure_brand(app)
    theme_module.configure_application(app)
    store = SettingsStore()
    path = getattr(store, "path", None)
    sys.exit(run_with_recovery(path.parent if path else None, "classic",
                               lambda: _run_classic(app, store)))


def _run_classic(app, store):
    theme_module.apply_theme(app, store.get("theme"))
    window = VideoWindow(store)
    window.show()
    if not store.get("first_run_done"):
        OnboardingDialog(window).exec()
        store.set("first_run_done", True)
    return app.exec()


if __name__ == "__main__":
    main()
