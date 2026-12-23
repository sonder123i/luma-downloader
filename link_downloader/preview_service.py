"""Keep artwork work separate from the foreground parse and download queues."""
import base64
from collections import OrderedDict

from PySide6.QtCore import QObject, QTimer, Signal, Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QWidget, QLabel, QHBoxLayout

from .download_job import DownloadJob
from .media_presentation import MediaPresentation
from .quality_details import sanitize
from .video_details import sanitize as sanitize_video_details


def decode_pixels(frame, *, edge=384):
    w, h = frame.get("width"), frame.get("height")
    data = frame.get("rgba")
    if not (type(w) is int and type(h) is int and 0 < w <= edge and 0 < h <= edge
            and isinstance(data, str) and len(data) <= edge * edge * 6):
        return QImage()
    try:
        raw = base64.b64decode(data, validate=True)
    except ValueError:
        return QImage()
    if len(raw) != w * h * 4:
        return QImage()
    return QImage(raw, w, h, w * 4, QImage.Format.Format_RGBA8888).copy()


class PreviewService(QObject):
    changed = Signal(str)

    def __init__(self, job):
        super().__init__(job if isinstance(job, QObject) else None)
        self.job = job
        self.current = None
        self.pending = OrderedDict()
        self.images = OrderedDict()
        self.generation = 0
        if isinstance(job, DownloadJob):
            job.preview_service = self

    def start(self, url):
        child = DownloadJob(self)
        self.current = child
        self.job.active = True
        child.generation = self.generation
        child.metadata_ready.connect(self.received)
        child.completed.connect(self.finished)
        child.start("inspect", url)
        child.request.update(preview=True, cached=list(self.images) + list(self.pending))

    def received(self, frame):
        child = self.sender()
        if child is not self.current:
            return
        self.current = None
        key = frame.get("cover_key")
        if child.generation != self.generation:
            frame["cover_key"] = ""
            child.cancel()
        elif key and key not in self.images and key not in self.pending:
            if len(self.pending) >= 2:
                old_key, old = self.pending.popitem(last=False)
                old.cancel()
                self.changed.emit(old_key)
            self.pending[key] = child
            timer = QTimer(child)
            timer.setSingleShot(True)
            timer.timeout.connect(child.cancel)
            timer.start(8000)
        elif key in self.images:
            self.images.move_to_end(key)
        self.job.finish(dict(frame, kind="result"))

    def finished(self, frame):
        child = self.sender()
        child.deleteLater()
        if self.current is child:
            self.current = None
            if frame.get("kind") == "result" and "title" not in frame:
                frame = dict(kind="error", text="未收到视频信息，请重新解析。")
            self.job.finish(frame)
            return
        key = next((k for k, v in self.pending.items() if v is child), None)
        if key is None:
            return
        del self.pending[key]
        image = decode_pixels(frame)
        if not image.isNull():
            self.images[key] = image
            while len(self.images) > 32:
                self.images.popitem(last=False)
        self.changed.emit(key)

    def clear(self):
        self.generation += 1
        jobs = list(self.pending.values())
        self.pending.clear()
        self.images.clear()
        for child in jobs:
            child.cancel()
        self.changed.emit("")


def presentation(frame, revision):
    return MediaPresentation(
        row_id=str(revision), revision=revision, state="ready",
        title=frame.get("title") or "未命名视频",
        platform=frame.get("platform", ""), author=frame.get("author", ""),
        published=frame.get("published", ""), duration_ms=frame.get("duration_ms"),
        description=frame.get("description", ""), tags=frame.get("tags", ""),
        codec=frame.get("codec", ""), bitrate=frame.get("bitrate", ""),
        cover_state="loading" if frame.get("cover_key") else "empty",
        quality_details=sanitize(frame.get("quality_details")),
        video_details=sanitize_video_details(frame.get("video_details")),
    )


class PreviewStrip(QWidget):
    """Small details fallback for the existing forms until MediaCard integration."""
    def __init__(self, service):
        super().__init__()
        self.service = service
        self.key = ""
        self.image = QLabel()
        self.image.setAccessibleName("视频封面")
        self.text = QLabel()
        self.text.setWordWrap(True)
        self.text.setTextFormat(Qt.TextFormat.PlainText)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.image)
        layout.addWidget(self.text, 1)
        service.changed.connect(self.refresh)
        self.hide()

    def bind(self, item=None, key=""):
        self.key = key
        self.text.clear()
        if item:
            fields = [item.platform, item.author, item.published]
            if isinstance(item.duration_ms, int) and item.duration_ms > 0:
                m, s = divmod(item.duration_ms // 1000, 60)
                fields.append(f"{m // 60}:{m % 60:02}:{s:02}" if m >= 60 else f"{m}:{s:02}")
            self.text.setText("  ·  ".join(filter(None, fields)))
        self.refresh("")

    def refresh(self, key):
        if key and self.key != key:
            return
        self.image.clear()
        image = self.service.images.get(self.key)
        if image is not None:
            self.image.setPixmap(QPixmap.fromImage(image).scaled(
                160, 90, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        elif self.key in self.service.pending:
            self.image.setText("封面加载中…")
        elif self.key:
            self.image.setText("暂无封面")
        self.image.setVisible(bool(self.key))
        self.setVisible(bool(self.key or self.text.text()))
