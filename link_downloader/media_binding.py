"""Bridge between the read-only media cards and existing page controllers."""
from collections import OrderedDict
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Signal, Qt, QSize
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QDialog, QVBoxLayout, QLabel, QPushButton

from .result_dialog import ResultDialog
from .public_covers import PublicCovers
from .quality_details import SIZE_EXACT
from .media_presentation import MediaPresentation
from .ui.media_card import MediaCard
from .ui.video_details import VideoDetailsDialog
from .video_details import has_details, sanitize


class SessionMedia(QObject):
    changed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.records = OrderedDict()
        self.images = OrderedDict()
        db = getattr(parent, "db_path", None)
        self.disk = PublicCovers(db.parent) if isinstance(db, Path) else None
        self.waiting = {}
        self.disk_index = self.disk.index() if self.disk else set()

    def remember(self, kind, identity, item, key, service, public=False):
        if not identity or item is None:
            return
        index = kind, identity
        self.waiting.pop(index, None)
        if self.disk:
            self.disk_index.discard(self.disk.path(*index))
            self.disk.discard(*index)
            if public is True and key:
                self.waiting[index] = key
        self.records[index] = (item, key)
        self.records.move_to_end(index)
        if len(self.records) > 1024:
            old, _ = self.records.popitem(last=False)
            self.waiting.pop(old, None)
        if key in service.images:
            self.put(key, service.images[key])
        else:
            self.changed.emit()

    def put(self, key, image):
        for index, pending in list(self.waiting.items()):
            if pending == key:
                self.disk.save(*index, image)
                self.disk_index = self.disk.index()
                del self.waiting[index]
        self.images[key] = image
        self.images.move_to_end(key)
        if len(self.images) > 192:
            self.images.popitem(last=False)
        self.changed.emit()

    def cover_usage(self):
        """Count only files eligible for clearing, without decoding any image."""
        if self.disk is None:
            return len(self.images), 0, 0
        try:
            files = self.disk.entries()
            return len(self.images), len(files), sum(p.lstat().st_size for p in files)
        except OSError:
            return None

    def clear(self):
        self.images.clear()
        self.records.clear()
        self.waiting.clear()
        self.disk_index.clear()
        cleared = self.disk is None or self.disk.clear()
        self.changed.emit()
        return cleared

    def get(self, kind, identity):
        index = kind, identity
        item, key = self.records.get(index, (None, index))
        image = self.images.get(key)
        if image is None and self.disk_index and self.disk.path(*index) in self.disk_index:
            image = self.disk.load(*index)
            if image is not None:
                self.images[key] = image
                if len(self.images) > 192:
                    self.images.popitem(last=False)
        return item, image


def session(history):
    if not isinstance(history, QObject):
        return SessionMedia()
    if not isinstance(getattr(history, "_media_session", None), SessionMedia):
        history._media_session = SessionMedia(history)
    return history._media_session


def set_thumbnail(row, image, column=0, *, large=False):
    if image is None:
        if not row.icon(column).isNull():
            row.setIcon(column, QIcon())
        return
    size = QSize(160, 96) if large else QSize(64, 40)
    row.treeWidget().setIconSize(size)
    row.setIcon(column, QIcon(QPixmap.fromImage(image).scaled(
        size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)))


def with_quality(item, height, sizes, details=None):
    if item is None:
        return None
    key = str(height or "auto")
    size = sizes.get(key)
    shown = details if details is not None else (getattr(item, "quality_details", None) or {})
    return replace(item, quality=f"{height}p" if height else "自动最佳",
                   quality_key=key, size_bytes=size,
                   estimated=size is not None and shown.get(key, {}).get("size_kind") != SIZE_EXACT,
                   quality_details=shown)


class BoundCard(MediaCard):
    def __init__(self, mode, service=None, history=None):
        super().__init__(mode)
        self.service = service
        self.media = session(history)
        self.key = ""
        self.picture = None
        self.targets = {}
        self.sizes = {}
        self.details = {}
        self._details_dialog = None
        self._details_owner = None
        self.hide()
        self.cover.installEventFilter(self)
        self.cover.setToolTip("查看详情与封面")
        self.cover.setCursor(Qt.CursorShape.PointingHandCursor)
        self.action_requested.connect(self.dispatch)
        if service is not None:
            service.changed.connect(self.arrived)

    def eventFilter(self, watched, event):
        if (watched is getattr(self, "cover", None)
                and event.type() == QEvent.Type.MouseButtonRelease
                and event.button() == Qt.MouseButton.LeftButton and self.item):
            self.show_result()
            return True
        return super().eventFilter(watched, event)

    def arrived(self, key):
        image = self.service.images.get(key)
        if image is not None:
            self.media.put(key, image)
        if self.item and (not key or self.key == key):
            self.display(self.item, self.service.images.get(self.key))

    def bind_result(self, item=None, key="", sizes=None, details=None):
        self.key = key
        self.sizes = sizes or {}
        self.details = details if details is not None else (getattr(item, "quality_details", None) or {})
        self.display(item, self.service.images.get(key) if self.service else None)

    def quality_changed(self, height, mode="video"):
        if self.item:
            item = with_quality(self.item, height, self.sizes, self.details)
            if mode != "video":
                # Audio/cover/subtitle/danmaku/clip rows must not keep a
                # previous row's video properties or size on screen.
                item = replace(item, quality=item.quality if mode == "clip" else "",
                               size_bytes=None, estimated=False,
                               quality_key="", quality_details={})
            self.display(item, self.picture)

    def clear(self):
        self.close_details()
        super().clear()

    def close_details(self):
        dialog = getattr(self, "_details_dialog", None)
        self._details_dialog = None
        self._details_owner = None
        if dialog is not None:
            dialog.close()

    def _forget_details(self, dialog):
        if self._details_dialog is dialog:
            self._details_dialog = None
            self._details_owner = None

    def show_details(self) -> bool:
        """Open sanitised video details for the current row; no target button needed."""
        item = self.item
        if item is None:
            return False
        details = sanitize(getattr(item, "video_details", None))
        if not has_details(details):
            return False
        self.close_details()
        dialog = VideoDetailsDialog(item, details, self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.finished.connect(lambda _result, box=dialog: self._forget_details(box))
        self._details_dialog = dialog
        self._details_owner = (item.row_id, item.revision)
        dialog.open()
        return True

    def show_result(self):
        """Open the cover/description snapshot used by the CN5 result card."""
        if self.item:
            ResultDialog(self, self.item, self.picture).open()

    def display(self, item, image=None):
        owner = (item.row_id, item.revision) if item is not None else None
        if owner != self._details_owner:
            self.close_details()
        if image is None and self.picture is not None:
            for popup in self.findChildren(QDialog):
                if popup.objectName() != "videoDetails":
                    popup.close()
        if (item is None or self.item is None
                or image is None and self.picture is not None
                or not self.item.accepts_cover(item.row_id, item.revision)):
            for popup in self.findChildren(ResultDialog):
                popup.close()
        self.picture = image
        if item is None:
            self.clear()
            self.hide()
            return
        loading = self.service and self.key in self.service.pending
        state = "ready" if image is not None else "loading" if loading else "empty"
        self.bind(replace(item, cover_state=state))
        if image is not None or self.has_cover():
            self.set_cover(item.row_id, item.revision, image)
        self.sync_buttons()
        self.show()

    def sync_buttons(self):
        for button in self.findChildren(QPushButton):
            name = button.property("action")
            if not name:
                continue
            target = self.targets.get(name)
            if name in ("preview", "details"):
                # Both dialogs are local snapshots; no page target is needed.
                button.setEnabled(self.item is not None)
                if name == "preview":
                    button.setAccessibleName("查看详情与封面")
                    button.setToolTip("查看详情、复制信息或保存预览图")
            else:
                button.setEnabled(target is not None and target.isEnabled())
                if target and name in ("resume", "relink"):
                    button.setText(target.text())
                    button.setAccessibleName(target.text())
                    button.setToolTip(target.text())

    def dispatch(self, row_id, revision, action):
        if not self.item or not self.item.accepts_cover(row_id, revision) or action not in self.actions():
            return
        target = self.targets.get(action)
        if target and target.isEnabled():
            target.click()
        elif action == "preview":
            self.show_result()
        elif action == "details":
            self.show_details()


KIND_QUALITY = {
    "download_audio": "仅音频",
    "download_cover": "封面",
    "download_subtitle": "字幕",
    "download_danmaku": "弹幕",
    "download_clip": "片段",
}

# These statuses keep or discard the recorded percentage for the video lane:
# the queue zeroes ``percent`` on finish and on restart, so a zero there is
# "not measured", not "nothing downloaded".
VIDEO_UNKNOWN_PERCENT = frozenset({"paused", "failed", "cancelled", "skipped"})


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def task_quality(task):
    """The quality this task will actually produce, never the page default."""
    limit = task.get("height_limit")
    if _number(limit) and limit > 0:
        return f"≤ {int(limit)}p"
    height = task.get("height")
    if _number(height) and height > 0:
        return f"{int(height)}p"
    kind = KIND_QUALITY.get(task.get("operation"))
    if kind:
        return kind
    if task.get("provider") != "video":
        return ""
    return "自动最佳"


def progress_ratio(task):
    """0..1 only for measured progress; None when the queue cannot know it."""
    if task.get("status") == "completed":
        return 1.0
    if task.get("provider") == "video":
        if task.get("status") in VIDEO_UNKNOWN_PERCENT:
            return None
        percent = task.get("percent")
        if _number(percent) and 0 <= percent <= 100:
            return percent / 100
        return None
    size, downloaded = task.get("size"), task.get("downloaded")
    if _number(size) and _number(downloaded) and size > 0 and downloaded >= 0:
        # Never report 100% while the engine still calls the task running.
        return min(0.99, downloaded / size)
    return None


def queue_snapshot(task, original, message, platform=""):
    status = task.get("status")
    state = {"running":"downloading", "cancelled":"failed", "cancelling":"processing"}.get(status, status)
    base = original or MediaPresentation(row_id=task["id"], revision=0, title="", state="queued",
                                         quality="")
    quality = task_quality(task) or base.quality
    size_bytes, estimated = base.size_bytes, base.estimated
    if task.get("provider") != "video":
        size = task.get("size")
        size_bytes = int(size) if _number(size) and size > 0 else None
        estimated = False
    elif quality in KIND_QUALITY.values():
        # An audio/cover/subtitle row has no meaningful video size estimate.
        size_bytes, estimated = None, False
    return replace(base, row_id=task["id"], title=task["name"], state=state,
                   platform=platform or base.platform, quality=quality,
                   size_bytes=size_bytes, estimated=estimated,
                   progress=progress_ratio(task), status_text=message)


def history_snapshot(entry, file, original, status):
    base = original or MediaPresentation(row_id=entry.history_id, revision=0,
                                         title=entry.title or "视频", state="ready")
    if file is None:
        return replace(base, row_id=entry.history_id, state="completed" if entry.files else "ready",
                       status_text=f"已下载 {len(entry.files)} 个文件" if entry.files else "已解析")
    size = None
    if status == "present":
        try:
            size = Path(file.path).stat().st_size
        except OSError:
            status = "missing"
    return replace(base, row_id=entry.history_id, title=Path(file.path).name,
                   state="completed" if status == "present" else "missing",
                   quality="", size_bytes=size, estimated=False)
