"""Browse parsed history, reopen shares and locate downloaded files."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .history import HistoryEntry, file_status
from .media_binding import BoundCard, set_thumbnail, history_snapshot
from .pan_dialogs import plain_label
from .ui.components import Card, EmptyState
from .ui.gemini_workspace import SectionHeader
from .ui.icons import icon
from .ui.theme import LIGHT


USER_ROLE = Qt.ItemDataRole.UserRole
SOURCE_LABELS = {
    "video": "视频",
    "baidu": "百度网盘",
    "quark": "夸克网盘",
    "pan123": "123云盘",
    "mega": "Mega",
}
FILE_STATUS = {
    "present": "存在",
    "missing": "文件已移动或删除",
    "unavailable": "无法访问",
}


def time_text(value):
    return value.astimezone().strftime("%Y-%m-%d %H:%M")


class HistoryPage(QWidget):
    reopen = Signal(str, str)

    def __init__(self, history, parent=None):
        super().__init__(parent)
        self.history = history
        self.entries: tuple[HistoryEntry, ...] = ()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)

        filter_bar = QFrame(self)
        filter_bar.setObjectName("cardFlat")
        filter_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        filters = QHBoxLayout(filter_bar)
        filters.setContentsMargins(12, 8, 12, 8)
        filters.setSpacing(8)
        self.query = QLineEdit(placeholderText="搜索标题、链接或文件路径")
        self.query.setAccessibleName("历史搜索")
        self.query.setClearButtonEnabled(True)
        self.query.addAction(icon("search", LIGHT.text_faint, 15), QLineEdit.ActionPosition.LeadingPosition)
        self.source = QComboBox()
        self.source.setAccessibleName("来源筛选")
        self.source.addItem("全部来源", None)
        for key in ("video", "baidu", "quark", "pan123", "mega"):
            self.source.addItem(SOURCE_LABELS[key], key)
        self.file_filter = QComboBox()
        self.file_filter.setAccessibleName("文件状态筛选")
        self.file_filter.addItem("全部文件", None)
        self.file_filter.addItem("有下载文件", "present")
        self.file_filter.addItem("文件缺失", "missing")
        self.search_button = QPushButton("搜索")
        self.search_button.setObjectName("primary")
        self.search_button.setIcon(icon("search", LIGHT.accent_text, 15, disabled=LIGHT.text_faint))
        self.refresh_button = QPushButton("刷新")
        self.refresh_button.setObjectName("chipButton")
        self.refresh_button.setIcon(icon("refresh", LIGHT.text_muted, 15, disabled=LIGHT.text_faint))
        filters.addWidget(self.query, 1)
        filters.addWidget(self.source)
        filters.addWidget(self.file_filter)
        filters.addWidget(self.search_button)
        filters.addWidget(self.refresh_button)
        self.large_covers = QPushButton("大封面")
        self.large_covers.setObjectName("chipButton")
        self.large_covers.setCheckable(True)
        self.large_covers.setAccessibleName("切换历史大封面")
        self.large_covers.toggled.connect(self.toggle_covers)
        filters.addWidget(self.large_covers)
        layout.addWidget(filter_bar)

        self.error_label = plain_label()
        self.error_label.setObjectName("status")
        self.error_label.setProperty("pill", "true")
        self.error_label.setProperty("state", "error")
        self.error_label.hide()
        layout.addWidget(self.error_label)

        self.history_card = Card(self, padding=16, spacing=10)
        self.history_header = SectionHeader("历史记录与本地文件", "")
        self.history_card.add(self.history_header)
        self.items = QTreeWidget()
        self.items.setAccessibleName("历史记录")
        self.items.setHeaderLabels(["标题 / 文件", "来源", "最近解析", "状态"])
        self.items.setUniformRowHeights(True)
        self.items.setAlternatingRowColors(True)
        self.items.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        header = self.items.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.history_card.add(self.items, 1)
        self.empty = EmptyState(
            "还没有历史记录",
            "解析过的链接和下载完成的文件会出现在这里，可重新打开或定位。",
            glyph="history",
        )
        self.history_card.add(self.empty, 1)
        layout.addWidget(self.history_card, 1)
        self.media_card = BoundCard("history", history=history)
        layout.addWidget(self.media_card)
        self.media_card.media.changed.connect(self.refresh_media)

        actions_bar = QFrame(self)
        actions_bar.setObjectName("cardFlat")
        actions_bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        actions_wrap = QVBoxLayout(actions_bar)
        actions_wrap.setContentsMargins(12, 8, 12, 8)
        actions_wrap.setSpacing(6)
        actions = QHBoxLayout()
        actions.setSpacing(6)
        self.clear_covers = QPushButton("清除封面缓存")
        self.clear_covers.setObjectName("ghost")
        self.clear_covers.setToolTip("清除当前会话和本地缩略图，保留历史记录与下载文件")
        self.reopen_button = QPushButton("重新打开")
        self.reopen_button.setObjectName("primary")
        self.reopen_button.setIcon(icon("refresh", LIGHT.accent_text, 15, disabled=LIGHT.text_faint))
        self.open_button = QPushButton("打开文件")
        self.open_button.setObjectName("chipButton")
        self.open_button.setIcon(icon("file", LIGHT.text_muted, 15, disabled=LIGHT.text_faint))
        self.folder_button = QPushButton("打开所在文件夹")
        self.folder_button.setObjectName("chipButton")
        self.folder_button.setIcon(icon("folder", LIGHT.text_muted, 15, disabled=LIGHT.text_faint))
        self.copy_path_button = QPushButton("复制路径")
        self.copy_path_button.setObjectName("copyPath")
        self.copy_path_button.setToolTip("只复制选中下载文件的本地路径，不复制链接、提取码或其他字段")
        self.copy_path_button.setIcon(icon("clipboard", LIGHT.text_muted, 15, disabled=LIGHT.text_faint))
        self.relocate_button = QPushButton("重新定位")
        self.relocate_button.setObjectName("relocate")
        self.relocate_button.setToolTip(
            "仅为文件已缺失的选中记录指定新位置；无法校验内容，只修改历史，不移动文件"
        )
        self.relocate_button.setIcon(icon("link", LIGHT.text_muted, 15, disabled=LIGHT.text_faint))
        self.actions = actions
        self.extra_row = QWidget()
        extra_actions = QHBoxLayout(self.extra_row)
        extra_actions.setContentsMargins(0, 0, 0, 0)
        extra_actions.setSpacing(6)
        self.extra_actions = extra_actions
        self._actions_compact = None
        self.arrange_actions(False)
        actions_wrap.addLayout(actions)
        actions_wrap.addWidget(self.extra_row)
        layout.addWidget(actions_bar)

        self.notice = plain_label()
        self.notice.setObjectName("status")
        self.notice.setProperty("pill", "true")
        layout.addWidget(self.notice)

        self.search_button.clicked.connect(self.refresh)
        self.refresh_button.clicked.connect(self.refresh)
        self.query.returnPressed.connect(self.refresh)
        self.source.currentIndexChanged.connect(self.refresh)
        self.file_filter.currentIndexChanged.connect(self.refresh)
        self.query.textChanged.connect(self.queue_search)
        self.items.itemDoubleClicked.connect(self.open_selected)
        for keys, slot in (
            ("Ctrl+F", self.query.setFocus),
            ("F5", self.refresh),
            ("Ctrl+Return", self.reopen_selected),
        ):
            shortcut = QShortcut(QKeySequence(keys), self)
            shortcut.activated.connect(slot)
        self.media_card.targets = {"open": self.open_button, "locate": self.folder_button,
                                   "relink": self.relocate_button}
        self.items.currentItemChanged.connect(self.update_controls)
        self.reopen_button.clicked.connect(self.reopen_selected)
        self.open_button.clicked.connect(self.open_file)
        self.folder_button.clicked.connect(self.open_folder)
        self.copy_path_button.clicked.connect(self.copy_path)
        self.relocate_button.clicked.connect(self.relocate_selected)
        self.history.changed.connect(self.history_changed)
        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(250)
        self.search_timer.timeout.connect(self.refresh)
        self.history.failed.connect(self.show_error)
        if self.history.error:
            self.show_error(self.history.error)
        self.update_empty_state()
        self.update_controls()

    def update_empty_state(self):
        empty = self.items.topLevelItemCount() == 0
        self.history_header.set_badge("" if empty else f"{len(self.entries)} 条")
        self.empty.setVisible(empty)
        self.items.setVisible(not empty)

    def arrange_actions(self, compact):
        """Wrap the action row so the copy control stays reachable when narrow."""
        for row in (self.actions, self.extra_actions):
            while row.count():
                widget = row.takeAt(0).widget()
                if widget is not None:
                    widget.setParent(self)
        self._actions_compact = compact
        if compact:
            for button in (self.clear_covers, self.open_button, self.folder_button):
                self.actions.addWidget(button)
            self.actions.addStretch(1)
            for button in (self.reopen_button, self.copy_path_button, self.relocate_button):
                self.extra_actions.addWidget(button)
            self.extra_actions.addStretch(1)
        else:
            self.actions.addWidget(self.clear_covers)
            self.actions.addStretch(1)
            for button in (self.reopen_button, self.open_button,
                           self.folder_button, self.copy_path_button,
                           self.relocate_button):
                self.actions.addWidget(button)
        self.extra_row.setVisible(compact)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < 900
        if compact != self._actions_compact:
            self.arrange_actions(compact)

    def apply_palette(self, palette):
        self.empty.refresh(palette)
        self.media_card.refresh(palette)
        self.search_button.setIcon(icon("search", palette.accent_text, 15, disabled=palette.text_faint))
        self.refresh_button.setIcon(icon("refresh", palette.text_muted, 15, disabled=palette.text_faint))
        self.reopen_button.setIcon(icon("refresh", palette.accent_text, 15, disabled=palette.text_faint))
        self.open_button.setIcon(icon("file", palette.text_muted, 15, disabled=palette.text_faint))
        self.folder_button.setIcon(icon("folder", palette.text_muted, 15, disabled=palette.text_faint))
        self.copy_path_button.setIcon(icon("clipboard", palette.text_muted, 15, disabled=palette.text_faint))
        self.relocate_button.setIcon(icon("link", palette.text_muted, 15, disabled=palette.text_faint))
        actions = self.query.actions()
        if actions:
            actions[0].setIcon(icon("search", palette.text_faint, 15))

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def history_changed(self):
        if self.isVisible():
            self.refresh()

    def show_error(self, message):
        self.error_label.setText(message)
        self.error_label.setVisible(bool(message))

    def refresh(self):
        if not self.history.available:
            self.entries = ()
            self.items.clear()
            self.update_empty_state()
            self.show_error(self.history.error or "历史记录不可用。")
            self.notice.setText("")
            self.update_controls()
            return
        entries = self.history.search(self.query.text(), source=self.source.currentData())
        entries = self.filter_by_files(entries)
        self.entries = entries
        self.items.clear()
        for index, entry in enumerate(entries):
            title = entry.title or entry.reopen_url or "（无标题）"
            item = QTreeWidgetItem([
                title,
                SOURCE_LABELS.get(entry.source, entry.source),
                time_text(entry.last_parsed_at),
                f"{len(entry.files)} 个文件" if entry.files else "—",
            ])
            item.setData(0, USER_ROLE, ("entry", index, -1))
            item.setToolTip(0, entry.reopen_url or title)
            self.items.addTopLevelItem(item)
            self.history_thumbnail(item, entry)
            for file_index, file in enumerate(entry.files):
                child = QTreeWidgetItem([
                    Path(file.path).name,
                    "",
                    time_text(file.completed_at),
                    FILE_STATUS[file_status(file.path)],
                ])
                child.setData(0, USER_ROLE, ("file", index, file_index))
                child.setToolTip(0, str(file.path))
                item.addChild(child)
            item.setExpanded(True)
        if self.history.error:
            self.show_error(self.history.error)
        self.notice.setText(f"共 {len(entries)} 条记录。" if entries else "没有符合条件的记录。")
        self.update_empty_state()
        self.update_controls()

    def queue_search(self, _text):
        self.search_timer.start()

    def filter_by_files(self, entries):
        """Apply the file-state filter without changing the stored records."""
        wanted = self.file_filter.currentData()
        if wanted is None:
            return entries
        result = []
        for entry in entries:
            states = [file_status(file.path) for file in entry.files]
            if wanted == "present" and "present" in states:
                result.append(entry)
            elif wanted == "missing" and any(state != "present" for state in states):
                result.append(entry)
        return result

    def open_selected(self, *_args):
        """Double-click opens the file when there is one, else reopens the link."""
        entry, file = self.selection()
        if file is not None:
            self.open_file()
        elif entry is not None and entry.reopen_url:
            self.reopen_selected()

    def selection(self):
        item = self.items.currentItem()
        if item is None:
            return None, None
        data = item.data(0, USER_ROLE)
        if not data:
            return None, None
        kind, entry_index, file_index = data
        if not 0 <= entry_index < len(self.entries):
            return None, None
        entry = self.entries[entry_index]
        file = entry.files[file_index] if kind == "file" and 0 <= file_index < len(entry.files) else None
        return entry, file

    def update_controls(self):
        entry, file = self.selection()
        self.reopen_button.setEnabled(bool(entry and entry.reopen_url))
        self.open_button.setEnabled(file is not None)
        self.folder_button.setEnabled(file is not None)
        self.copy_path_button.setEnabled(file is not None)
        missing = file is not None and file_status(file.path) == "missing"
        self.relocate_button.setEnabled(missing)

        card = self.media_card
        if entry and entry.source == "video":
            base, image = card.media.get("history", entry.history_id)
            if file is not None:
                detail, thumbnail = card.media.get("task", file.task_id)
                if detail is not None or thumbnail is not None:
                    base, image = detail or base, thumbnail
            card.display(history_snapshot(entry, file, base, file_status(file.path) if file else ""), image)
        else:
            card.display(None)

    def history_thumbnail(self, row, entry):
        image = self.media_card.media.get("history", entry.history_id)[1]
        set_thumbnail(row, image, large=self.large_covers.isChecked())

    def toggle_covers(self, large):
        self.large_covers.setText("小封面" if large else "大封面")
        self.items.setUniformRowHeights(not large)
        self.items.setIconSize(QSize(160, 96) if large else QSize(64, 40))
        self.refresh_media()

    def refresh_media(self):
        for index, entry in enumerate(self.entries):
            row = self.items.topLevelItem(index)
            if row is not None:
                self.history_thumbnail(row, entry)
        self.update_controls()

    def reopen_selected(self):
        entry, _file = self.selection()
        if entry is None or not entry.reopen_url:
            return
        self.notice.setText("已把保存的地址送回入口重新解析。")
        self.reopen.emit(entry.source, entry.reopen_url)

    def open_file(self):
        entry, file = self.selection()
        if file is None:
            return
        status = file_status(file.path)
        if status != "present":
            self.notice.setText(
                f"无法打开：{FILE_STATUS[status]}。原路径仍保留在历史中：{file.path}"
            )
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(file.path))):
            self.notice.setText("系统无法打开这个文件，请检查文件关联。")

    def open_folder(self):
        entry, file = self.selection()
        if file is None:
            return
        folder = Path(file.path).parent
        if not folder.is_dir():
            self.notice.setText("保存目录已移动或删除，原路径仍保留在历史中。")
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder))):
            self.notice.setText("保存位置无法打开，可能已移动或删除。")

    def copy_path(self):
        """Copy only the selected local file path, never a URL or other field."""
        entry, file = self.selection()
        if file is None:
            return
        status = file_status(file.path)
        if status != "present":
            self.notice.setText(
                f"无法复制：{FILE_STATUS[status]}。原路径仍保留在历史中：{file.path}"
            )
            return
        try:
            QApplication.clipboard().setText(str(file.path))
        except RuntimeError:
            self.notice.setText("无法访问剪贴板。")
            return
        self.notice.setText("已复制选中文件的本地路径。")

    def relocate_selected(self):
        """Point a missing recorded file at an existing same-name file.

        Only the history record is rewritten; the chosen file is never moved,
        copied or deleted.  The confirmation defaults to "no" and the selected
        record is rechecked after the dialogs so a stale row cannot be changed.
        """
        entry, file = self.selection()
        if (entry is None or file is None
                or file_status(file.path) != "missing"):
            return
        chosen, _filter = QFileDialog.getOpenFileName(
            self, "重新定位缺失文件", str(file.path.parent),
            f"{file.path.name} (*{file.path.suffix});;所有文件 (*)",
        )
        if not chosen:
            self.notice.setText("已取消重新定位，原路径仍保留在历史中。")
            return
        if Path(chosen).name != file.path.name or file_status(Path(chosen)) != "present":
            self.notice.setText("请选择与原文件同名的现有文件。")
            return
        answer = QMessageBox.question(
            self, "重新定位缺失文件",
            "已选中同名文件，但无法校验文件内容是否与历史记录一致。"
            "只会修改历史记录中的文件路径，不会移动、复制或删除文件。是否继续？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            self.notice.setText("已取消重新定位，原路径仍保留在历史中。")
            return
        current_entry, current_file = self.selection()
        stale = (
            current_entry is None or current_entry.history_id != entry.history_id
            or current_file is None or current_file.task_id != file.task_id
            or current_file.path != file.path
            or file_status(current_file.path) != "missing"
        )
        if stale:
            self.notice.setText("选中的历史记录已变化，已取消重新定位。")
            return
        try:
            ok = self.history.relocate(entry, file, Path(chosen), confirmed=True)
        except (OSError, ValueError, RuntimeError):
            ok = False
        if ok:
            self.notice.setText("已更新历史中的文件路径，文件未被移动。")
        else:
            self.notice.setText("重新定位失败，历史记录未改动。请确认文件仍缺失且文件名一致。")
