"""One background media job per workbench."""
from pathlib import Path
from threading import Thread

from PySide6.QtCore import QObject, Property, Signal, Slot
from PySide6.QtWidgets import QFileDialog

from ..toolbox import Job, OutputError, Selection


class Toolbox(QObject):
    changed = Signal()
    _progress = Signal(int, str)
    _finished = Signal(str, str)

    def __init__(self, parent):
        super().__init__(parent)
        self._files = {}
        self._job = None
        self._thread = None
        self._status = ""
        self._percent = 0
        self._result = ""
        self._progress.connect(self._update)
        self._finished.connect(self._finish)

    @Property("QVariantMap", notify=changed)
    def state(self):
        return dict(busy=self._job is not None, message=self._status, percent=self._percent,
                    result=self._result, **{k: str(f.path) for k, f in self._files.items()})

    @Slot(int, str)
    def _update(self, percent, message):
        self._percent, self._status = percent, message
        self.changed.emit()

    @Slot(str, str)
    def _finish(self, message, result):
        self._job = self._thread = None
        self._result = result
        self._update(100 if result else 0, message)

    def select(self, key, path, stamp=None):
        if self._job:
            return
        self._files.pop(key, None)
        if key == "source":
            self._files.clear()
        try:
            if path:
                self._files[key] = Selection.select(path, stamp)
            self._finish("", "")
        except (OSError, OutputError, ValueError):
            self._finish("文件不可用或已变化，请重新选择本地成品。", "")

    @Slot(str)
    def choose(self, key):
        if self._job or key not in ("source", "zho", "eng"):
            return
        mask = "音视频 (*.mp4 *.mkv *.mov *.webm *.m4a *.mka *.mp3 *.flac)" if key == "source" else "字幕 (*.srt *.vtt)"
        path, _ = QFileDialog.getOpenFileName(None, "选择本地文件", "", mask)
        if path:
            self.select(key, Path(path))

    @Slot(str)
    def clearSubtitle(self, key):
        if key in ("zho", "eng"):
            self.select(key, None)

    @Slot(str, str, str, str, str)
    def start(self, mode, start, end, track, container):
        if self._job or "source" not in self._files:
            return
        source = self._files["source"]
        subtitles = [(key, self._files[key]) for key in ("zho", "eng") if key in self._files]
        number = int(track) if track.isdecimal() and len(track) <= 4 else 0
        job = self._job = Job(progress=self._progress.emit)
        self._result = ""
        self._update(0, "正在准备")

        def run():
            try:
                path = job.process(source, mode, start=start, end=end, track=number,
                                   container=container, subtitles=subtitles)
            except OutputError as error:
                self._finished.emit(str(error), "")
            except Exception:
                self._finished.emit("处理失败，请检查本地文件和工具。", "")
            else:
                self._finished.emit("已验证并保存", str(path))

        self._thread = Thread(target=run, name="local-media")
        self._thread.start()

    @Slot()
    def cancel(self):
        if self._job:
            self._job.cancel()

    def shutdown(self):
        self.cancel()
        if self._thread:
            self._thread.join()
