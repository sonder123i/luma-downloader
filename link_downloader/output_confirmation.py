"""C10 single-item confirmation. Shared queue handles each output independently."""
from pathlib import Path
import shutil

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                               QHBoxLayout, QScrollArea, QLineEdit, QVBoxLayout)
from . import clip_download
from .output_plan import EXTENSIONS, plan_path, render_stem
from .ui.output_options import OutputChoice, OutputOptions, OutputPreview, Resource

LABELS = dict(video="视频", audio="音频 MP3", cover="封面", subtitle="字幕",
              danmaku="弹幕", clip="视频片段")


class Confirmation(QDialog):
    def __init__(self, page, entry):
        super().__init__(page)
        self.setWindowTitle("确认下载")
        self.resize(900, min(720, self.screen().availableGeometry().height()-64))
        self.page, self.entry = page, entry
        self.directory = page.directory.text()
        self.revision = 1
        self.height = page.quality.currentData()
        layout = QVBoxLayout(self)
        self.options = OutputOptions()
        area = QScrollArea()
        area.setWidgetResizable(True)
        area.setWidget(self.options)
        layout.addWidget(area, 1)
        self.tracks = QComboBox()
        self.tracks.setAccessibleName("字幕轨道")
        for track in page._clean_subtitle_tracks(entry.get("subtitle_tracks")):
            self.tracks.addItem(page._subtitle_label(track), {k: track[k] for k in ("language", "kind")})
        self.tracks.setCurrentIndex(max(0, page.subtitle_track.currentIndex()))
        layout.addWidget(self.tracks)
        row = QHBoxLayout()
        self.times = []
        for old in (page.clip_start, page.clip_end):
            field = QLineEdit(old.text())
            field.setPlaceholderText(old.placeholderText())
            field.setAccessibleName(old.accessibleName())
            row.addWidget(field)
            field.textChanged.connect(self.defer)
            self.times.append(field)
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
        self.confirm = buttons.addButton("确认加入队列", QDialogButtonBox.ButtonRole.AcceptRole)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.submit)
        layout.addWidget(buttons)
        available = dict(video=True, audio=entry.get("audio_available", True),
                         cover=bool(entry.get("cover_key")), subtitle=self.tracks.count(),
                         danmaku=page.danmaku_enabled(entry), clip=page.clip_usable(entry))
        self.resources = tuple(Resource(k, label, "" if available[k] else "未发现可用资源")
                               for k, label in LABELS.items())
        self.options.refresh(page.output_palette)
        self.options.set_options(self.resources, OutputChoice(page.output_mode.currentData(), (),
                                                             "{title}", "rename"), self.revision)
        self.timer = QTimer(self, singleShot=True, interval=180)
        self.timer.timeout.connect(self.update_preview)
        self.options.changed.connect(self.defer)
        self.options.browse_requested.connect(self.browse)
        self.update_preview()

    def defer(self, *_):
        self.confirm.setEnabled(False)
        self.timer.start()

    def browse(self, *_):
        directory = QFileDialog.getExistingDirectory(self, "选择保存目录", self.directory)
        if directory:
            self.directory = directory
            self.revision += 1
            self.options.set_options(self.resources, self.options.choice(), self.revision)
            self.update_preview()

    def build(self, choice):
        entry = self.entry
        keys = (choice.primary, *choice.extras)
        allowed = {r.key for r in self.resources if not r.reason}
        if (not set(keys) <= allowed or len(keys) != len(set(keys))
                or choice.extras and (choice.primary != "video" or
                                      not set(choice.extras) <= {"cover", "subtitle", "danmaku"})):
            raise ValueError("请重新选择可用资源。")
        fields = dict(title=entry["title"], author=getattr(entry.get("presentation"), "author", ""),
                      collection=entry.get("collection_title"), index=entry.get("index_for_output"))
        stem = render_stem(choice.template, fields, self.directory)
        names, requests, warnings = [], [], []
        if any("{" + k + "}" in choice.template and not value for k, value in fields.items()):
            warnings.append("缺少的命名字段将使用“未命名”")
        total = 0
        unknown = False
        for key in keys:
            op = "download" if key == "video" else "download_" + key
            size = entry.get("sizes", {}).get(str(self.height or "auto")) if key == "video" else None
            spec = dict(stem=stem, conflict=choice.conflict, required_bytes=size)
            request = dict(url=entry.get("enqueue_url") or entry["candidate"].url,
                           directory=self.directory, operation=op, output=spec,
                           name=f"{stem}（{LABELS[key]}）", height=self.height if key in ("clip", "video") else None)
            if key == "subtitle":
                request["subtitle_track"] = self.tracks.currentData()
            if key == "clip":
                request["clip_range"] = clip_download.parse_range(
                    *(field.text() for field in self.times), duration_ms=entry["duration_ms"])
            requests.append(request)
            extensions = EXTENSIONS[op]
            path = plan_path(self.directory, stem, extensions[0], choice.conflict)
            if len(extensions) > 1:
                names.append(stem + "（" + LABELS[key] + "，格式待定）")
                warnings.append("实际扩展名及重名处理在保存时确定")
            elif path is None:
                names.append(stem + extensions[0] + "（跳过）")
                continue
            else:
                names.append(path.name)
            total += size or 0
            unknown |= size is None
        free = shutil.disk_usage(self.directory).free
        if unknown:
            warnings.append("含未知大小，已知部分约 %d 字节" % total)
        preview = OutputPreview(self.directory, tuple(names[:3]), len(names), None if unknown else total,
                                free, "。".join(dict.fromkeys(warnings)), "可用空间不足" if total > free else "")
        return requests, preview

    def update_preview(self):
        choice = self.options.choice()
        self.tracks.setVisible("subtitle" in (choice.primary, *choice.extras))
        for field in self.times:
            field.setVisible(choice.primary == "clip")
        try:
            self.requests, preview = self.build(choice)
        except (ValueError, OSError, clip_download.ClipError) as exc:
            message = "请检查保存目录与可用空间。" if isinstance(exc, OSError) else str(exc)
            preview = OutputPreview(self.directory, (), 0, None, None, error=message)
        accepted = self.options.set_preview(self.revision, choice, preview)
        self.confirm.setEnabled(accepted and not preview.error)

    def submit(self):
        self.update_preview()
        if not self.confirm.isEnabled():
            return
        page = self.page
        if page.selected_entry() is not self.entry or self.entry["status"] != "ready":
            self.reject()
            return
        try:
            tasks = page.video.enqueue_outputs(self.requests)
            if not tasks:
                raise OSError
        except (OSError, ValueError):
            self.options.set_preview(self.revision, self.options.choice(), OutputPreview(
                self.directory, (), 0, None, None, error="无法入队，请检查队列、目录与可用空间。"))
            return
        for task in tasks:
            if self.entry["history_id"]:
                page.history.bind(self.entry["history_id"], task["id"])
            page.preview_strip.media.remember("task", task["id"], self.entry.get("presentation"),
                self.entry.get("cover_key", ""), page.previews, self.entry.get("public_cover"))
        message = f"已加入 {len(tasks)} 个任务。"
        self.entry.update(status="queued", message=message)
        page.set_row_status(self.entry, message)
        page.show_detail(self.entry)
        page.set_notice(message)
        self.accept()
