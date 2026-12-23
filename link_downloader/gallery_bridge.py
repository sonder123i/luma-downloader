"""Gallery picker integration. Keep all transport and image decoding off the GUI thread."""
import json
import sys
from collections import Counter, OrderedDict
from hashlib import sha256
from importlib.util import find_spec
from itertools import count
from pathlib import Path

from PySide6.QtCore import QObject, QProcess, QTimer, Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QPushButton, QVBoxLayout

from . import xiaohongshu_gallery
from .episode_bridge import SelectionDialog
from .preview_service import decode_pixels
from .media_presentation import MediaPresentation
from .windows_job import attach_process, close_job

PLATFORMS = {"gallery": "抖音", "kuaishou": "快手", "instagram": "Instagram", "x": "X", "xiaohongshu": "小红书"}
MODES = set(PLATFORMS)
_revisions = count(1)


def available():
    return find_spec("link_downloader.ui.gallery_picker") is not None


def snapshot(entry, row_type):
    rows, selectable, checked = [], {}, []
    for item in entry["collection"]:
        index = item["index"]
        token = item["selection"]
        uid = sha256(f"{entry['mode']}:{entry['canonical_url']}:{token}".encode()).hexdigest()
        done = entry.get("entry_states", {}).get(index) == "done"
        slot = token.partition(".")[2].partition(".")[0]
        number = (int(slot) or index) if slot.isdecimal() else index
        rows.append(row_type(uid=uid, number=number, kind=item["media_kind"], title=item["title"],
                             reason="已加入队列" if done else ""))
        if not done:
            selectable[uid] = (index, token)
            if index in entry["checked_indexes"]:
                checked.append(uid)
    return rows, selectable, checked


class GallerySession(QObject):
    def __init__(self, picker, revision, entry, choices, notice):
        super().__init__(picker)
        self.picker, self.revision, self.choices = picker, revision, choices
        self.notice = notice
        self.request = dict(site=entry["mode"], url=entry["canonical_url"])
        if entry["mode"] == "xiaohongshu":
            # A short link is expanded once by the platform reader; its
            # validated in-memory share context is kept on the entry and must
            # not be replaced by the short address itself.
            source = entry.get("context_url") or entry["candidate"].url
            if xiaohongshu_gallery.share_context(source):
                self.request["context_url"] = source
        self.process = QProcess(self)
        self.process.setProgram(str(Path(sys.executable).with_name("python.exe")))
        self.process.setArguments(["-m", "link_downloader.gallery_worker"])
        self.process.setWorkingDirectory(str(Path(__file__).resolve().parents[1]))
        self.process.readyReadStandardOutput.connect(self.read)
        self.process.readyReadStandardError.connect(self.process.readAllStandardError)
        self.process.finished.connect(self.failed)
        self.process.errorOccurred.connect(self.failed)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.failed)
        self.handle = None
        self.current = None
        self.queue = OrderedDict()
        self.cache = OrderedDict()
        self.closed = False
        self.buffer = bytearray()
        picker.visible_requested.connect(self.visible)
        picker.preview_requested.connect(self.preview)

    def visible(self, revision, uids):
        if revision != self.revision:
            return
        for uid in uids:
            choice = self.choices.get(uid)
            if not choice or choice[1].startswith("audio.") or self.closed:
                self.picker.set_thumbnail(uid, revision, QImage())
            elif uid in self.cache:
                self.cache.move_to_end(uid)
                self.picker.set_thumbnail(uid, revision, self.cache[uid])
            elif self.current != (uid, False):
                self.queue[uid, False] = None
        self.pump()

    def preview(self, uid, revision):
        if revision != self.revision or uid not in self.choices or self.closed:
            return
        if self.choices[uid][1].startswith("audio."):
            self.notice.setText("音频没有可预览的图片。")
            return
        if self.current != (uid, True):
            self.queue[uid, True] = None
            self.queue.move_to_end((uid, True), last=False)
        self.notice.setText("正在读取大图…")
        self.pump()

    def pump(self):
        if self.closed or self.current or not self.queue:
            return
        if self.handle is None:
            if self.process.state() == QProcess.ProcessState.NotRunning:
                self.timer.start(15000)
                self.process.start()
            return
        self.current, _ = self.queue.popitem(last=False)
        uid, large = self.current
        self.write(dict(selection=self.choices[uid][1], large=large))
        self.timer.start(25000)

    def write(self, data):
        self.process.write(json.dumps(data).encode() + b"\n")

    def read(self):
        self.buffer.extend(self.process.readAllStandardOutput().data())
        if len(self.buffer) > 6_000_000:
            self.failed()
            return
        while not self.closed and b"\n" in self.buffer:
            line, _, self.buffer = self.buffer.partition(b"\n")
            try:
                frame = json.loads(line)
                if frame["kind"] == "ready" and self.handle is None:
                    self.handle = attach_process(frame["pid"])
                    self.write(self.request)
                    self.request.clear()
                elif frame["kind"] == "pixels" and self.current:
                    uid, large = self.current
                    self.timer.stop()
                    image = decode_pixels(frame, edge=1024 if large else 256)
                    if large:
                        self.show_preview(image)
                    else:
                        self.cache[uid] = image
                        if len(self.cache) > 96:
                            self.cache.popitem(last=False)
                        self.picker.set_thumbnail(uid, self.revision, image)
                    self.current = None
                else:
                    self.failed()
                    return
            except (ValueError, KeyError, TypeError, OSError):
                self.failed()
                return
            self.pump()

    def show_preview(self, image):
        if image.isNull():
            self.notice.setText("此项暂无大图，仍可勾选下载。")
            return
        self.notice.clear()
        dialog = QDialog(self.picker)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.setWindowTitle("图片预览")
        label = QLabel()
        size = self.picker.screen().availableGeometry().size() * 0.8
        pix = QPixmap.fromImage(image)
        if pix.width() > size.width() or pix.height() > size.height():
            pix = pix.scaled(size, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
        label.setPixmap(pix)
        QVBoxLayout(dialog).addWidget(label)
        dialog.open()

    def failed(self, *_):
        if self.closed:
            return
        pending = list(self.queue) + ([self.current] if self.current else [])
        self.stop()
        self.notice.setText("预览暂不可用，仍可勾选下载。")
        for uid, large in pending:
            if not large:
                self.picker.set_thumbnail(uid, self.revision, QImage())

    def stop(self):
        if self.closed:
            return
        self.closed = True
        self.timer.stop()
        self.queue.clear()
        self.cache.clear()
        self.request.clear()
        self.process.closeWriteChannel()
        if self.handle is not None:
            close_job(self.handle)
            self.handle = None
        if self.process.state() != QProcess.ProcessState.NotRunning:
            self.process.kill()
            self.process.waitForFinished(500)


def remember_selected(page, entry, choices, session):
    media = page.preview_strip.media
    images = {}
    for uid, (index, token) in choices.items():
        image = session.cache.get(uid)
        if index in entry["checked_indexes"] and image is not None and not image.isNull():
            images[uid] = image
    if not images:
        return
    for uid, image in images.items():
        media.images[uid] = image
        media.images.move_to_end(uid)
    while len(media.images) > 192:
        media.images.popitem(last=False)
    entry["gallery_keys"] = {token:uid for uid, (_, token) in choices.items() if uid in images}
    first = next(iter(images))
    base = MediaPresentation(row_id=first, revision=session.revision, title=entry["title"], state="ready")
    media.remember("history",entry.get("history_id"),base,first,media)


def remember_task(page, entry, item, task):
    keys = entry.get("gallery_keys")
    if not keys:
        return
    media = page.preview_strip.media
    key = keys.get(item["selection"], "")
    base = MediaPresentation(row_id=task["id"], revision=0, title=item["title"], state="queued")
    media.remember("task", task["id"], base, key, media)


def choose(page):
    from .ui.gallery_picker import GalleryPicker, GalleryRow
    entry = page.selected_entry()
    if not entry or entry["status"] != "ready" or entry["mode"] not in MODES:
        return
    revision = next(_revisions)
    rows, choices, checked = snapshot(entry, GalleryRow)
    dialog = SelectionDialog(page)
    dialog.resize(900, 560)
    from .ui.gallery_picker_model import KIND_LABELS
    counts = Counter(row.kind for row in rows)
    totals = " · ".join(f"{label} {counts[k]}" for k, label in KIND_LABELS.items() if counts[k])
    dialog.setWindowTitle(f"{PLATFORMS[entry['mode']]}图集预览与选择 · 共 {len(rows)} 项 · {totals}")
    layout = QVBoxLayout(dialog)
    picker = GalleryPicker(parent=dialog)
    layout.addWidget(picker)
    notice = QLabel("仅预览图片和海报。应用选择后，点击加入下载队列保存原媒体。")
    layout.addWidget(notice)
    session = GallerySession(picker, revision, entry, choices, notice)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText("应用选择")
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("取消")
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    for button in dialog.findChildren(QPushButton):
        button.setAutoDefault(False)
        button.setDefault(False)
    try:
        palette = getattr(page.window(), "palette", None)
        if hasattr(palette, "accent") and hasattr(picker, "refresh"):
            picker.refresh(palette)
        picker.set_rows(rows, checked=checked, revision=revision)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if (page.selected_entry() is not entry or entry["status"] != "ready"
                or snapshot(entry, GalleryRow)[1] != choices):
            page.set_notice("作品已变化，请重新选择。", error=True)
            return
        entry["checked_indexes"] = {choices[uid][0] for uid in picker.checked_ids() if uid in choices}
        remember_selected(page, entry, choices, session)
        page.fill_collection(entry)
    finally:
        session.stop()
        dialog.deleteLater()
