"""A shared download list backed by the video queue and the cloud engine."""

import json
from html import escape
from pathlib import Path

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QHBoxLayout, QHeaderView, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget

from .media_binding import BoundCard, progress_ratio, queue_snapshot, set_thumbnail, task_quality
from . import dash_resume
from .media_resume import Checkpoint, fingerprint
from .pan_dialogs import plain_label
from .pan_engine import engine_events, PROVIDERS as SHARE_PROVIDERS, error_text
from .media_ranges import MAX_CONNECTIONS
from .scheduler import ScheduleDialog
from .failure_help import failure_help
from .transfer_metrics import describe
from PySide6.QtWidgets import QLabel, QSpinBox, QLineEdit, QComboBox, QFileDialog, QApplication, QFrame, QMessageBox
from .ui.components import Card
from .ui.gemini_workspace import SectionHeader
from .ui.icons import icon
from .ui.theme import LIGHT


USER_ROLE = Qt.ItemDataRole.UserRole
PROVIDERS = {**SHARE_PROVIDERS, "telegram": "Telegram"}
STATUSES = {"skipped": "同名已跳过", "queued": "等待中", "running": "下载中", "paused": "已暂停", "completed": "已完成",
            "failed": "失败", "cancelled": "已取消", "cancelling": "正在取消"}


def size_text(size):
    if size < 0:
        return "—"
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if size < 1024 or unit == "TiB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def progress_text(task):
    """Percentage only when the queue measured one; unknown stays a dash."""
    if task.get("status") == "completed":
        return "100% · 校验通过" if task.get("verified") else "100%"
    ratio = progress_ratio(task)
    if ratio is not None:
        return f"{int(round(ratio * 100))}%"
    downloaded = task.get("downloaded")
    if task.get("provider") != "video" and _number(downloaded) and downloaded > 0:
        # A known byte count is honest progress even without a total.
        return size_text(downloaded)
    return "—"


def transfer_text(task):
    """Known byte totals and remaining time; percent and speed stay in 进度."""
    if task.get("status") == "completed":
        # A finished row must not carry the last in-flight byte count.
        return ""
    if task.get("provider") == "video":
        source = task.get("transfer")
    else:
        source = {"downloaded_bytes": task.get("downloaded"), "total_bytes": task.get("size")}
        if task.get("status") == "running":
            source["speed"] = task.get("speed")
    return " · ".join(part for part in describe(source).split(" · ")
                      if part and not part.endswith("/s"))


# E03: an interrupted local task gets one short, honest next step. A recorded
# checkpoint is only a candidate: the engine still verifies it on resume, so
# none of these labels promises that a resume will succeed.
_RELINK_TOKENS = ("链接过期", "地址已失效", "重新解析", "源地址变更", "资源已变更")
_WEB_CHECKPOINT = "检测到断点记录：继续时先校验，一致才续传，否则从头下载。"
_WEB_CHANGED = "源地址已变更：继续时重新校验，不拼接旧断点；请重新解析或从头下载。"
_DASH_CHECKPOINT = "检测到分片断点记录：继续时核对清单，变化则从头下载，不拼接不同资源。"
_FRESH_DOWNLOAD = "没有可用断点：继续或重试将从头下载。"
_RELINK = "源可能已过期或变更：请重新解析链接，确认资源后再下载。"


def _web_checkpoint_state(task):
    """Inspect the durable direct-media checkpoint without changing it."""
    task_id, folder, url = task.get("id"), task.get("saveDir"), task.get("url")
    if not all(isinstance(value, str) and value for value in (task_id, folder, url)):
        return "none"
    try:
        point = Checkpoint(folder, task_id, url)
        if not point.meta.is_file() or not point.part.is_file():
            return "none"
        if point.meta.is_symlink() or point.meta.stat().st_size > 4096:
            return "none"
        with point.meta.open("rb") as stream:
            raw = stream.read(4097)
        if len(raw) > 4096:
            return "none"
        record = json.loads(raw)
    except (OSError, ValueError, TypeError, RecursionError):
        return "none"
    return "valid" if isinstance(record, dict) and record.get("source") == fingerprint(url) else "changed"


def _dash_checkpoint(task):
    """Whether a native DASH/simple-HLS checkpoint record is present."""
    task_id, folder = task.get("id"), task.get("saveDir")
    if not isinstance(task_id, str) or not isinstance(folder, str) or not folder:
        return False
    try:
        return dash_resume.available(folder, task_id)
    except (OSError, ValueError):
        return False


def recovery_text(task):
    """One honest next step for a selected paused or failed local task."""
    if not isinstance(task, dict) or task.get("provider") != "video":
        return ""
    if task.get("status") not in {"paused", "failed"}:
        return ""
    error = task.get("error")
    if isinstance(error, dict):
        error = error.get("message")
    if isinstance(error, str) and any(token in error.casefold() for token in _RELINK_TOKENS):
        return _RELINK
    operation = task.get("operation", "download")
    if operation == "download_web_media":
        state = _web_checkpoint_state(task)
        if state == "changed":
            return _WEB_CHANGED
        if state == "valid":
            return _WEB_CHECKPOINT
        return _FRESH_DOWNLOAD
    if operation == "download" and _dash_checkpoint(task):
        return _DASH_CHECKPOINT
    return _FRESH_DOWNLOAD


class DownloadQueue(QWidget):
    task_finished = Signal(dict)

    def __init__(self, video, engine, parent=None, *, history=None):
        super().__init__(parent)
        self.video = video
        self.engine = engine
        self.history = history
        self.rows = {}
        self.recovery_epoch = 0
        self.recovery_dialog = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.notice = plain_label()
        self.notice.setObjectName("status")
        self.notice.setProperty("pill", "true")
        self.notice.hide()
        self.video_notice = plain_label()
        self.video_notice.setObjectName("status")
        self.video_notice.setProperty("pill", "true")
        self.video_notice.setProperty("state", "error")
        self.video_notice.hide()
        layout.addWidget(self.video_notice)
        layout.addWidget(self.notice)
        self._matches = set()
        self._failed = set()
        self._retry_busy = False

        filters_bar = QFrame(self)
        filters_bar.setObjectName("cardFlat")
        filters_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        filters = QHBoxLayout(filters_bar)
        filters.setContentsMargins(12, 8, 12, 8)
        filters.setSpacing(8)
        self.query = QLineEdit(placeholderText="搜索文件名")
        self.query.setAccessibleName("搜索下载任务")
        self.query.setClearButtonEnabled(True)
        self.query.addAction(icon("search", LIGHT.text_faint, 15), QLineEdit.ActionPosition.LeadingPosition)
        filters.addWidget(self.query, 1)
        self.source_filter = QComboBox()
        self.status_filter = QComboBox()
        for combo, label, choices in (
            (self.source_filter, "全部来源", {"video": "视频", **PROVIDERS}),
            (self.status_filter, "全部状态", STATUSES),
        ):
            combo.setAccessibleName(label)
            combo.addItem(label, None)
            for key, name in choices.items():
                combo.addItem(name, key)
            filters.addWidget(combo)
            combo.currentIndexChanged.connect(self.refilter)
        self.query.textChanged.connect(self.refilter)
        self.counter = QLabel()
        self.counter.setObjectName("countBadge")
        filters.addWidget(self.counter)
        self.priority_button = QPushButton("设为优先")
        self.priority_button.setObjectName("chipButton")
        self.priority_button.setToolTip("本地任务优先调度，不中断正在下载的任务。暂停或失败的任务仍需手动继续。")
        self.priority_button.clicked.connect(self.toggle_priority)
        filters.addWidget(self.priority_button)
        self.retry_failed_button = QPushButton("重试失败项")
        self.retry_failed_button.setObjectName("tonal")
        self.retry_failed_button.setToolTip("只重试当前筛选内的失败任务")
        self.retry_failed_button.clicked.connect(self.retry_filtered)
        filters.addWidget(self.retry_failed_button)
        layout.addWidget(filters_bar)

        self.queue_card = Card(self, padding=16, spacing=8)
        self.queue_header = SectionHeader("下载队列与传输状态")
        self.queue_card.add(self.queue_header)
        queue_layout = self.queue_card.body
        self.tasks = QTreeWidget()
        self.tasks.setObjectName("downloadTasks")
        self.tasks.setAccessibleName("下载任务")
        self.tasks.setHeaderLabels(["文件", "来源", "状态", "进度", "质量", "传输", "保存位置"])
        self.tasks.setRootIsDecorated(False)
        self.tasks.setUniformRowHeights(True)
        self.tasks.setAlternatingRowColors(True)
        header = self.tasks.header()
        header.setStretchLastSection(False)
        for column in (1, 3, 4):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        header.resizeSection(2, 160)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.Interactive)
        header.resizeSection(5, 320)
        for column in (0, 6):
            header.setSectionResizeMode(column, QHeaderView.ResizeMode.Stretch)
        queue_layout.addWidget(self.tasks, 1)
        self.transfer_label = plain_label()
        self.transfer_label.setAccessibleName("选中任务传输详情")
        self.transfer_label.hide()
        queue_layout.addWidget(self.transfer_label)
        self.recovery_hint = plain_label()
        self.recovery_hint.setObjectName("recoveryHint")
        self.recovery_hint.setAccessibleName("恢复说明")
        self.recovery_hint.hide()
        queue_layout.addWidget(self.recovery_hint)
        self.retry_directory_button = QPushButton("换目录重试")
        self.retry_directory_button.setObjectName("chipButton")
        self.retry_directory_button.setToolTip("仅更改选中任务的目录。旧目录的文件和断点保留，不会迁移。")
        self.retry_directory_button.clicked.connect(self.retry_directory)
        self.retry_directory_button.hide()
        self.failure_key = None
        self.failure_hint = plain_label()
        self.diagnostic_button = QPushButton("查看诊断")
        self.diagnostic_button.setObjectName("chipButton")
        self.diagnostic_button.setCheckable(True)
        self.diagnostic_button.toggled.connect(self.toggle_diagnostic)
        self.diagnostic_text = plain_label()
        self.copy_diagnostic_button = QPushButton("复制脱敏诊断")
        self.copy_diagnostic_button.setObjectName("chipButton")
        self.copy_diagnostic_button.clicked.connect(self.copy_diagnostic)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        actions.addWidget(self.failure_hint, 1)
        actions.addWidget(self.diagnostic_button)
        actions.addWidget(self.retry_directory_button)
        self.remove_completed_button = QPushButton("从队列移除")
        self.remove_completed_button.setObjectName("ghost")
        self.remove_completed_button.setToolTip("只移除选中的已完成任务，保留文件和历史记录。")
        self.remove_completed_button.clicked.connect(self.confirm_remove_completed)
        self.remove_completed_button.hide()
        actions.addWidget(self.remove_completed_button, 0, Qt.AlignmentFlag.AlignRight)
        queue_layout.addLayout(actions)
        details = QHBoxLayout()
        details.setSpacing(8)
        details.addWidget(self.diagnostic_text, 1)
        details.addWidget(self.copy_diagnostic_button)
        queue_layout.addLayout(details)
        layout.addWidget(self.queue_card, 1)
        self.update_failure({})
        self.media_card = BoundCard("queue", history=history)
        layout.addWidget(self.media_card)
        self.media_card.media.changed.connect(self.refresh_media)

        controls_bar = QFrame(self)
        controls_bar.setObjectName("cardFlat")
        controls_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        controls_layout = QVBoxLayout(controls_bar)
        controls_layout.setContentsMargins(14, 10, 14, 10)
        controls_layout.setSpacing(8)

        transfer = QHBoxLayout()
        self.web_worker = getattr(video, "web_worker", None)
        self.transfer_controls = QWidget()
        self.transfer_controls.setLayout(transfer)
        transfer.setContentsMargins(0, 0, 0, 0)
        self.transfer_controls.setVisible(self.web_worker is not None)
        self.connections = QSpinBox()
        self.connections.setRange(1, MAX_CONNECTIONS)
        self.connections.setValue(getattr(self.web_worker, "web_connections", MAX_CONNECTIONS))
        self.connections.setAccessibleName("网页直链最大连接数")
        self.speed_limit = QSpinBox()
        self.speed_limit.setRange(0, 1048576)
        self.speed_limit.setSuffix(" KiB/s")
        self.speed_limit.setSpecialValueText("不限速")
        self.speed_limit.setValue(getattr(self.web_worker, "web_limit_kib", 0))
        self.speed_limit.setAccessibleName("网页直链限速")
        transfer.addWidget(QLabel("网页直链  ·  最大连接数"))
        transfer.addWidget(self.connections)
        transfer.addWidget(QLabel("限速"))
        transfer.addWidget(self.speed_limit)
        transfer.addWidget(QLabel("下次启动任务时生效"))
        transfer.addStretch()
        self.telegram_dialog = None
        self.telegram_button = QPushButton("Telegram")
        self.telegram_button.setObjectName("chipButton")
        self.telegram_button.setToolTip("登录自己的账号，浏览有权访问的频道并选择媒体")
        self.telegram_button.clicked.connect(self.open_telegram)
        transfer.addWidget(self.telegram_button)
        controls_layout.addWidget(self.transfer_controls)
        self.connections.valueChanged.connect(self.configure_web)
        self.speed_limit.valueChanged.connect(self.configure_web)
        self.configure_web()

        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.local_batch = set()
        self.pan_batch = set()
        self.batch_busy = False
        self.schedule_button = QPushButton("调度设置")
        self.schedule_button.setObjectName("chipButton")
        self.batch_button = QPushButton("批量暂停")
        self.batch_button.setObjectName("tonal")
        self.batch_button.setToolTip("暂停当前等待和可恢复的任务，不中断没有断点的视频。")
        self.schedule_button.clicked.connect(self.open_schedule)
        self.batch_button.clicked.connect(self.toggle_batch)
        for button in (self.schedule_button, self.batch_button):
            button.setVisible(hasattr(video, "batch_waiting"))
            actions.addWidget(button)
        self.recovery_button = QPushButton("网盘恢复")
        self.recovery_button.setObjectName("chipButton")
        self.recovery_button.clicked.connect(self.open_recovery)
        actions.addWidget(self.recovery_button)
        actions.addStretch()
        self.open_button = QPushButton("打开保存位置")
        self.open_button.setObjectName("chipButton")
        self.open_button.setIcon(icon("folder", LIGHT.text_muted, 15, disabled=LIGHT.text_faint))
        self.cancel_button = QPushButton("取消视频")
        self.cancel_button.setObjectName("danger")
        self.pause_button = QPushButton("暂停网盘")
        self.pause_button.setObjectName("chipButton")
        self.pause_button.setIcon(icon("pause", LIGHT.text_muted, 15, disabled=LIGHT.text_faint))
        self.resume_button = QPushButton("继续 / 重试")
        self.resume_button.setObjectName("primary")
        self.resume_button.setIcon(icon("play", LIGHT.accent_text, 15, disabled=LIGHT.text_faint))
        for button in (self.open_button, self.cancel_button, self.pause_button, self.resume_button):
            actions.addWidget(button)
        controls_layout.addLayout(actions)
        layout.addWidget(controls_bar)

        video.changed.connect(self.update_task)
        if hasattr(video, "removed"):
            video.removed.connect(self.on_local_removed)
        video.storage_error.connect(self.show_video_error)
        engine.ready.connect(self.pan_ready)
        engine.stopped.connect(self.pan_stopped)
        engine_events(engine).connect(self.engine_event)
        self.media_card.targets = {"pause": self.pause_button, "resume": self.resume_button,
                                   "retry": self.resume_button}
        self.tasks.currentItemChanged.connect(self.update_controls)
        self.open_button.clicked.connect(self.open_location)
        self.cancel_button.clicked.connect(lambda: self.video.cancel(self.selected()["id"]))
        self.pause_button.clicked.connect(self.pause)
        self.resume_button.clicked.connect(self.resume)
        for task in video.tasks.values():
            self.update_task(task)
        self.refresh_media()
        self.show_video_error(video.error)
        self.update_controls()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # The selected row already has a full-width transfer summary.
        if hasattr(self, "tasks"):
            compact = event.size().width() < 960
            if self.tasks.isColumnHidden(5) != compact:
                self.tasks.setColumnHidden(5, compact)

    def apply_palette(self, palette):
        self.media_card.refresh(palette)
        self.open_button.setIcon(icon("folder", palette.text_muted, 15, disabled=palette.text_faint))
        self.pause_button.setIcon(icon("pause", palette.text_muted, 15, disabled=palette.text_faint))
        self.resume_button.setIcon(icon("play", palette.accent_text, 15, disabled=palette.text_faint))
        actions = self.query.actions()
        if actions:
            actions[0].setIcon(icon("search", palette.text_faint, 15))

    def open_telegram(self, address=""):
        address = address if isinstance(address, str) else ""
        from .telegram_dialog import TelegramDialog
        if self.telegram_dialog is not None:
            if address and not self.telegram_dialog.pending and not self.telegram_dialog.session:
                self.telegram_dialog.address.setText(address)
            self.telegram_dialog.raise_()
            return
        if not self.engine.online or self.engine.closing:
            self.show_notice("请先在网盘页连接下载引擎。", error=True)
            return
        dialog = TelegramDialog(self.engine, self)
        self.telegram_dialog = dialog
        if address:
            dialog.address.setText(address)
        dialog.added.connect(lambda tasks: self.load_pan_tasks(tasks, ""))
        def release(_result):
            self.telegram_dialog = None
            dialog.deleteLater()
        dialog.finished.connect(release)
        dialog.open()
        dialog.start()

    def open_schedule(self):
        dialog = ScheduleDialog(self)
        dialog.exec()
        dialog.deleteLater()

    def toggle_batch(self):
        if self.batch_busy:
            return
        online = self.engine.online and not self.engine.closing
        resume = bool(self.local_batch or self.pan_batch)
        if resume:
            paused = {k for k in self.local_batch if self.video.tasks.get(k, {}).get("status") == "paused"}
            restored = self.video.batch_waiting(paused, resume=True)
            self.local_batch = paused - restored
            ids = self.pan_batch.copy()
            if online:
                ids = {k for k in ids if self.rows.get(("pan", k), ({},))[0].get("status")
                       not in {"completed", "failed", "cancelled"}}
                self.pan_batch = ids.copy()
        else:
            self.local_batch = self.video.batch_waiting(set(self.video.tasks), resume=False)
            if self.video.writable:
                for key, task in list(self.video.tasks.items()):
                    if task["status"] == "running" and (
                            task.get("operation") == "download_web_media" or task.get("dashReady")):
                        self.local_batch.add(key)
                        self.video.pause(key)
            ids = {key for (kind, key), (task, _) in self.rows.items()
                   if kind == "pan" and task.get("status") in {"queued", "running"}} if online else set()
            self.pan_batch = ids.copy()
        if not ids or not online:
            if ids:
                self.show_notice("网盘引擎未连接，请连接后继续本批。", error=True)
            elif not resume and not self.local_batch:
                self.show_notice("没有可暂停的任务。尚无断点的视频会继续下载。")
            self.update_controls()
            return
        self.batch_busy = True
        self.update_controls()

        def done(_result, error):
            self.batch_busy = False
            if error:
                self.show_notice("部分引擎任务未能更新，请核对队列状态。", error=True)
            elif resume:
                self.pan_batch.difference_update(ids)
            self.update_controls()

        self.engine.request("resumeMany" if resume else "pauseMany", {"ids": sorted(ids)}, done)

    def configure_web(self):
        if self.web_worker is None:
            return
        self.web_worker.web_connections = self.connections.value()
        self.web_worker.web_limit_kib = self.speed_limit.value()
        self.connections.setEnabled(not self.speed_limit.value())
        self.connections.setToolTip("限速时使用单连接" if self.speed_limit.value()
                                    else "支持分段的较大文件可同时使用多个连接")

    def show_video_error(self, message):
        self.video_notice.setText(message)
        self.video_notice.setVisible(bool(message))
        self.update_controls()

    def show_notice(self, message, *, error=False):
        self.notice.setText(message)
        self.notice.setProperty("state", "error" if error else "")
        self.notice.style().unpolish(self.notice)
        self.notice.style().polish(self.notice)
        self.notice.setVisible(bool(message))

    def open_recovery(self):
        from .pan_recovery import RecoveryDialog
        if self.recovery_dialog is not None or not self.engine.online or self.engine.closing:
            return
        dialog = RecoveryDialog(self)
        self.recovery_dialog = dialog
        def release(*_):
            self.recovery_dialog = None
            dialog.deleteLater()
        dialog.finished.connect(release)
        dialog.open()

    def invalidate_recovery(self):
        self.recovery_epoch += 1
        if self.recovery_dialog is not None:
            self.recovery_dialog.reject()

    def pan_ready(self):
        self.invalidate_recovery()
        self.show_notice("")
        for key in [key for key in self.rows if key[0] == "pan"]:
            self.remove_row(key)
        self.engine.request("listTasks", callback=self.load_pan_tasks)
        self.update_controls()

    def pan_stopped(self, message):
        self.invalidate_recovery()
        if self.telegram_dialog is not None:
            self.telegram_dialog.reject()
        if message:
            self.show_notice(message, error=True)
        self.update_controls()

    def load_pan_tasks(self, tasks, error):
        if error:
            self.show_notice(error_text(error, "无法读取网盘任务，请重新连接网盘引擎。"), error=True)
        else:
            for task in tasks or []:
                if ("pan", task.get("id")) not in self.rows:
                    self.update_task(task)

    def engine_event(self, name, data):
        if name == "storageError":
            self.show_notice(data, error=True)
        elif name == "tasks":
            for task in data.get("updated") or []:
                self.update_pan_event(task)
            for task_id in data.get("removed") or []:
                self.remove_row(("pan", task_id))
        elif name == "progress":
            for update in data.get("items") or []:
                record = self.rows.get(("pan", update.get("id")))
                if record and record[0].get("status") == "running":
                    self.update_pan_event({**record[0], **update})

    def update_pan_event(self, task):
        key = ("pan", task.get("id"))
        previous = self.rows.get(key)
        old_status = previous[0].get("status") if previous else None
        self.update_task(task)
        if (old_status in {"running", "queued", "paused", "cancelling"}
                and task.get("status") in {"completed", "failed"}
                and task.get("provider") in PROVIDERS):
            self.task_finished.emit({k: task.get(k) or "" for k in
                                     ("id", "provider", "name", "status", "filePath")})

    def filter_row(self, key, task, row):
        visible = (self.status_filter.currentData() in (None, task.get("status"))
                   and self.source_filter.currentData() in (None, task.get("provider"))
                   and self.query.text().strip().casefold() in task["name"].casefold())
        self._failed.discard(key)
        if visible:
            self._matches.add(key)
            if task["status"] == "failed":
                self._failed.add(key)
        else:
            self._matches.discard(key)
            if row is self.tasks.currentItem():
                self.tasks.setCurrentItem(None)
        row.setHidden(not visible)

    def refresh_count(self):
        self.counter.setText(f"{len(self._matches)} / {len(self.rows)}")
        self.retry_failed_button.setText(f"重试失败项 ({len(self._failed)})")
        self.retry_failed_button.setEnabled(bool(self._failed) and not self._retry_busy and not self.batch_busy)

    def refilter(self):
        for key, (task, row) in self.rows.items():
            self.filter_row(key, task, row)
        self.update_controls()

    def toggle_priority(self):
        task = self.selected()
        if task.get("provider") == "video" and self.priority_button.isEnabled():
            self.video.set_priority(task["id"], 0 if task.get("priority") else 1)

    def retry_filtered(self):
        if self._retry_busy or self.batch_busy:
            return
        local = {key for source, key in self._failed if source == "video"}
        remote = {key for source, key in self._failed if source == "pan"}
        retried = self.video.retry_failed(local) if local else set()
        summary = f"本地已重新排队 {len(retried)} 项。"
        if len(retried) != len(local):
            summary += "部分本地任务未重新入队，请检查队列存储。"
        if not remote:
            self.show_notice(summary, error=len(retried) != len(local))
            return
        if not self.engine.online or self.engine.closing:
            self.show_notice(summary + "网盘引擎未连接，网盘任务未重试。", error=True)
            return
        self._retry_busy = True
        self.update_controls()

        def done(_result, error):
            self._retry_busy = False
            message = "网盘重试未全部成功，请核对状态。" if error else f"已提交 {len(remote)} 项网盘重试请求。"
            self.show_notice(summary + message, error=bool(error) or len(retried) != len(local))
            self.update_controls()

        self.engine.request("resumeMany", {"ids": sorted(remote)}, done)

    def on_local_removed(self, task_id):
        self.local_batch.discard(task_id)
        self.remove_row(("video", task_id))
        self.update_controls()

    def confirm_remove_completed(self):
        task = self.selected()
        if (not self.remove_completed_button.isEnabled() or task.get("provider") != "video"
                or task.get("status") != "completed"):
            return
        answer = QMessageBox.question(
            self, "从队列移除", "移除选中的已完成任务？下载文件和历史记录都会保留。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes or self.selected() is not task:
            return
        if self.video.remove_completed(task["id"]):
            self.show_notice("已从队列移除，文件和历史记录已保留。")
        else:
            self.show_notice("未能移除，请检查队列状态及写入权限。", error=True)

    def remove_row(self, key):
        if key in self.rows:
            _, row = self.rows.pop(key)
            self._matches.discard(key)
            self._failed.discard(key)
            self.tasks.takeTopLevelItem(self.tasks.indexOfTopLevelItem(row))
            self.refresh_count()

    def update_task(self, task):
        provider, task_id = task.get("provider"), task.get("id")
        if not task_id or (provider != "video" and provider not in PROVIDERS):
            return
        key = ("video" if provider == "video" else "pan", task_id)
        if key in self.rows:
            _, row = self.rows[key]
        else:
            row = QTreeWidgetItem()
            row.setData(0, USER_ROLE, key)
            self.tasks.insertTopLevelItem(0, row)
        self.rows[key] = (task, row)
        self.filter_row(key, task, row)
        self.refresh_count()
        phase = task.get("phase") or ""
        status = task["status"]
        message = STATUSES.get(status, status)
        if phase and (provider == "video" or status == "running"):
            message = phase
        if task.get("error") and status in {"failed", "cancelled", "paused"}:
            # Only a failed task can carry a scheduled retry; a paused or
            # cancelled snapshot must not promise an automatic retry.
            retry_at = (task.get("retryAt") or 0) if status == "failed" else 0
            message = (
                task["error"] if provider == "video"
                else error_text(
                    task["error"], "网盘下载失败，可重试。",
                    provider=provider, retry_at=retry_at,
                )
            )
        progress = progress_text(task)
        if provider == "video" and task.get("priority") and status in {"queued", "paused", "failed"}:
            message = "优先 · " + message
        location = task.get("filePath") or task.get("saveDir") or ""
        values = (task["name"], PROVIDERS.get(provider, "视频"), message, progress,
                  task_quality(task) or "—", transfer_text(task), location)
        for column, value in enumerate(values):
            row.setText(column, value)
            row.setToolTip(column, f"<qt>{escape(value)}</qt>" if value else "")
        speed = (task.get("transfer") or {}).get("speed") if provider == "video" else task.get("speed")
        if status == "running" and _number(speed) and speed > 0:
            row.setText(3, progress + f" · {size_text(speed)}/s")
        if row is self.tasks.currentItem():
            self.update_controls()
        if self.history is not None:
            self.history.observe(task)

    @staticmethod
    def transfer_info(task):
        if task.get("status") != "running":
            return ""
        if task.get("provider") == "video":
            return describe(task.get("transfer"))
        return describe(dict(downloaded_bytes=task.get("downloaded"), total_bytes=task.get("size"),
                             speed=task.get("speed")))

    def selected(self):
        row = self.tasks.currentItem()
        if row is None or row.isHidden():
            return {}
        key = row.data(0, USER_ROLE)
        return self.rows.get(tuple(key), ({}, None))[0] if key else {}

    def update_controls(self):
        self.refresh_count()
        self.batch_button.setText("继续本批" if self.local_batch or self.pan_batch else "批量暂停")
        waiting = any(self.video.tasks.get(k, {}).get("status") == "cancelling" for k in self.local_batch)
        self.batch_button.setEnabled(not self.batch_busy and not self._retry_busy and not waiting)
        task = self.selected()
        self.update_failure(task)
        self.update_recovery(task)
        measurement = self.transfer_info(task)
        self.transfer_label.setText("当前传输  " + measurement if measurement else "")
        self.transfer_label.setVisible(bool(measurement))
        status = task.get("status")
        is_video = task.get("provider") == "video"
        removable = is_video and status == "completed" and hasattr(self.video, "remove_completed")
        self.remove_completed_button.setVisible(removable)
        self.remove_completed_button.setEnabled(removable and self.video.writable and not self.video.closing)
        can_move = is_video and status == "failed" and hasattr(self.video, "retry_in_directory")
        self.retry_directory_button.setVisible(can_move)
        self.retry_directory_button.setEnabled(can_move and self.video.writable and not self.video.closing)
        self.priority_button.setText("取消优先" if is_video and task.get("priority") else "设为优先")
        self.priority_button.setEnabled(is_video and self.video.writable and hasattr(self.video, "set_priority")
                                        and status in {"queued", "paused", "failed"})
        online = self.engine.online and not self.engine.closing
        self.recovery_button.setEnabled(online and not self.batch_busy)
        self.open_button.setEnabled(bool(task.get("filePath") or task.get("saveDir")))
        web = is_video and task.get("operation") == "download_web_media"
        dash = is_video and bool(task.get("dashReady"))
        resumable = web or dash
        self.cancel_button.setEnabled(is_video and self.video.writable and (
            status in {"queued", "running"} or resumable and status in {"failed", "paused"}))
        pause = {"telegram": "暂停下载", "torrent": "暂停 BT"}
        self.pause_button.setText("暂停直链" if web else "暂停视频" if dash else
                                  pause.get(task.get("provider"), "暂停网盘"))
        self.pause_button.setEnabled((resumable and self.video.writable or online and not is_video)
                                     and status in {"queued", "running"})
        self.resume_button.setText("重新下载" if is_video and not resumable else "继续 / 重试")
        self.resume_button.setToolTip("校验断点后续传，无法校验时从头下载" if resumable else "")
        self.resume_button.setEnabled(
            is_video and self.video.writable and (status in {"failed", "cancelled", "paused"}
                                                  or status == "queued" and bool(self.video.error))
            or not is_video and online and status in {"paused", "failed"}
        )

        card = self.media_card
        message = self.tasks.currentItem().text(2) if self.tasks.currentItem() else ""
        if is_video and task:
            base, image = card.media.get("task", task["id"])
            card.display(queue_snapshot(task, base, message), image)
        elif task:
            card.display(queue_snapshot(task, None, message,
                                        platform=PROVIDERS.get(task.get("provider"), "")))
        else:
            card.display(None)

    def refresh_media(self):
        for (kind, identity), (_, row) in self.rows.items():
            if kind == "video":
                set_thumbnail(row, self.media_card.media.get("task", identity)[1])
        self.update_controls()

    def pause(self):
        task = self.selected()
        if task.get("provider") == "video":
            self.video.pause(task["id"])
        elif task:
            self.pan_action("pause")

    def resume(self):
        task = self.selected()
        if task.get("provider") == "video":
            self.video.retry(task["id"])
        elif task:
            self.pan_action("resume")

    def update_failure(self, task):
        hint, details = failure_help(task)
        key = (task.get("provider"), task.get("id")) if hint else None
        if key != self.failure_key:
            self.failure_key = key
            self.diagnostic_button.setChecked(False)
        self.failure_hint.setText(hint)
        self.failure_hint.setVisible(bool(hint))
        self.diagnostic_button.setVisible(bool(hint))
        self.diagnostic_text.setText(details)
        self.toggle_diagnostic(self.diagnostic_button.isChecked())

    def update_recovery(self, task):
        # Other rows may emit progress many times per second.
        key = tuple(task.get(k) for k in ("provider", "id", "status", "operation",
                                          "saveDir", "url", "error", "dashReady"))
        if key == getattr(self, "_recovery_key", None):
            return
        self._recovery_key = key
        text = recovery_text(task)
        self.recovery_hint.setText(text)
        self.recovery_hint.setVisible(bool(text))

    def toggle_diagnostic(self, expanded):
        visible = expanded and self.failure_key is not None
        self.diagnostic_text.setVisible(visible)
        self.copy_diagnostic_button.setVisible(visible)
        self.diagnostic_button.setText("收起诊断" if visible else "查看诊断")

    def copy_diagnostic(self):
        task = self.selected()
        hint, details = failure_help(task)
        if not details or not self.diagnostic_button.isChecked() or self.failure_key != (
                task.get("provider"), task.get("id")):
            return
        try:
            QApplication.clipboard().setText(details + "\n" + hint)
        except RuntimeError:
            self.show_notice("无法访问剪贴板。", error=True)
            return
        self.show_notice("已复制诊断，不含文件名、路径、链接或原始报错。")

    def retry_directory(self):
        task = self.selected()
        if task.get("provider") != "video" or task.get("status") != "failed":
            return
        folder = QFileDialog.getExistingDirectory(
            self, "选择重试目录（旧目录文件和断点保留）", task.get("saveDir", ""))
        if not folder or self.selected().get("id") != task["id"] or self.selected().get("provider") != "video":
            return
        if self.video.retry_in_directory(task["id"], folder):
            self.show_notice("任务已重新排队，原目录文件未改动。")
        else:
            self.show_notice("无法重新排队，请检查任务状态、目录写入权限和磁盘空间。", error=True)

    def open_location(self):
        task = self.selected()
        saved = task.get("saveDir")
        path = Path(saved) if saved else Path(task["filePath"]).parent
        if file := task.get("filePath"):
            if Path(file).parent.is_dir():
                path = Path(file).parent
        if not path.is_dir() or not QDesktopServices.openUrl(QUrl.fromLocalFile(str(path))):
            self.show_notice("保存位置无法打开，可能已移动或删除。", error=True)

    def pan_action(self, method):
        task = self.selected()
        if task:
            def done(_result, error):
                if error:
                    self.show_notice(error_text(error, "无法更新网盘任务，请重试。"), error=True)

            self.engine.request(method, {"id": task["id"]}, done)
