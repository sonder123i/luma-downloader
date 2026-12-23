"""Opt-in, workbench-only subscriptions. All store/queue access stays on the Qt thread."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import time
from urllib.parse import urlsplit

from PySide6.QtCore import QObject, Property, QIODevice, QSaveFile, QTimer, Signal, Slot

from . import bilibili, bilibili_collection, bilibili_favorites, bilibili_space, douyin_series, library
from .download_job import DownloadJob
from .history import HistoryStorageError
from .video_output import CODECS

INTERVAL = 3600
RESERVE = 1024**3
SOURCES = (
    ("inspect_space", bilibili_space.space_ref),
    ("inspect_collection", bilibili_collection.collection_ref),
    ("inspect_favorites", bilibili_favorites.favorites_ref),
)
MESSAGES = {
    "ready": "等待检查", "baseline": "已建立基线", "done": "检查完成",
    "quota": "已达配额", "window": "等待下载时段", "paused": "已暂停",
    "auth": "请核对登录和访问权限", "disk": "请检查保存目录及磁盘空间",
    "rate": "站点限流，稍后再检查", "network": "读取失败，稍后再检查",
    "queue": "队列任务失败，请在队列处理后恢复", "store": "无法写入队列或核对资源库",
    "queue_rate": "下载限流，请稍后在队列重试并恢复订阅",
    "queue_auth": "下载授权失效，请登录并在队列重试后恢复",
    "queue_disk": "下载空间不足，请清理磁盘并在队列重试后恢复",
    "format": "无法确认具体画质或编码，请手动解析",
}


def source(url):
    """Reconstruct the public page, retaining no arbitrary query or fragment."""
    if len(url) <= 2048 and urlsplit(url).scheme == "https":
        for operation, parse in SOURCES:
            if ref := parse(url):
                return operation, ref.canonical_url
        if ref := douyin_series.reference(url):
            return "inspect_douyin_series", ref[2]
        if ref := bilibili.video_ref(url):
            return "inspect_parts", ref.canonical_url(1)
    raise ValueError("unsupported subscription")


def snapshot(operation, url, frame):
    # The existing list jobs validate bounded pagination before returning.
    # Never advance a position cursor through a moving feed.
    rows = frame.get("parts" if operation == "inspect_parts" else "entries")
    douyin = operation == "inspect_douyin_series"
    if douyin:
        rows = douyin_series.clean_rows(rows)
    if not isinstance(rows, list) or not rows:
        raise ValueError
    pages = {}
    for row in rows:
        raw = row["url"]
        item = library.public_identity(raw)
        if (item.get("mediaType") != "video" or "#" in raw
                or item["site"] != ("douyin" if douyin else "bilibili")
                or operation == "inspect_parts" and item["canonicalId"] != bilibili.video_ref(url).vid):
            raise ValueError
        pages[item["canonicalUrl"]] = None
    return tuple(pages)


def version_key(url, directory, height, codec, extension):
    item = library.public_identity(url)
    if (item.get("mediaType") != "video" or "#" in url or type(height) is not int
            or not 0 < height < 65536 or codec not in CODECS or extension not in ("mp4", "webm", "mkv")):
        raise ValueError
    fields = (item["site"], item["canonicalId"], item.get("part"), "download",
              height, codec, "quality", extension, os.path.normcase(os.path.normpath(directory)))
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()


def matching_task(tasks, key, extension):
    for task in tasks:
        if (task.get("operation", "download") != "download" or task.get("policy") != "quality"
                or any(task.get(k) for k in ("output", "output_stem", "parent_id", "site_video",
                                              "embed", "clip_range", "subtitle_track", "height_limit"))):
            continue
        try:
            if key == version_key(task["url"], task["saveDir"], task["height"], task["video_codec"], extension):
                return task
        except (ValueError, KeyError, TypeError):
            continue


def reason(message):
    text = str(message).lower()
    if re.search("429|限流|限制了请求|频率|频繁|限制了访问|拒绝了访问|rate_limit|too many", text):
        return "rate"
    if re.search("401|403|登录|授权|权限|私密|不公开|不可访问|访问限制|访问受限|会员|login|session|forbidden|denied", text):
        return "auth"
    if re.search("磁盘|空间不足|可用空间|disk full|no space", text):
        return "disk"
    return "network"


def failed_task_state(task):
    cause = reason(task.get("error", ""))
    return "queue_" + cause if cause in ("disk", "auth", "rate") else "queue"


@dataclass
class Feed:
    url: str
    directory: str
    baseline: bool
    start: int
    end: int
    batch: int
    daily: int
    enabled: bool = False
    state: str = "ready"
    last: int = 0
    due: int = 0
    retry: int = 0
    failures: int = 0
    day: int = 0
    used: int = 0
    fresh: int = 0
    # Canonical episode -> [resolved version, queue id]. Empty pair = baseline.
    seen: dict = field(default_factory=dict)
    reservation: list = field(default_factory=list)

    def validate(self):
        if (source(self.url)[1] != self.url or not Path(self.directory).is_absolute()
                or Path(self.directory).drive.startswith("\\\\")
                or type(self.enabled) is not bool or type(self.baseline) is not bool
                or self.state not in MESSAGES
                or any(type(n) is not int or n < 0 for n in (self.start, self.end, self.batch,
                    self.daily, self.last, self.due, self.retry, self.failures, self.day, self.used, self.fresh))
                or max(self.last, self.due, self.retry) > 32503680000
                or max(self.start, self.end) > 23 or not 1 <= self.batch <= self.daily <= 100
                or not isinstance(self.seen, dict) or not isinstance(self.reservation, list)):
            raise ValueError
        for url, (key, tid) in self.seen.items():
            if (library.public_identity(url).get("canonicalUrl") != url
                    or key and not re.fullmatch("[a-f0-9]{64}", key)
                    or tid and not re.fullmatch("[a-f0-9]{32}", tid)):
                raise ValueError
        if self.reservation:
            page, key, ext = self.reservation
            if (library.public_identity(page).get("canonicalUrl") != page
                    or not re.fullmatch("[a-f0-9]{64}", key) or ext not in ("mp4", "webm", "mkv")):
                raise ValueError

    def gate(self, now):
        local = datetime.fromtimestamp(now)
        day = local.date().toordinal()
        if day > self.day:
            self.day, self.used = day, 0
        if self.used >= self.daily:
            return "quota"
        if self.start != self.end and (local.hour - self.start) % 24 >= (self.end - self.start) % 24:
            return "window"
        try:
            if not Path(self.directory).is_dir() or shutil.disk_usage(self.directory).free < RESERVE:
                return "disk"
        except OSError:
            return "disk"
        return ""


class Subscriptions(QObject):
    changed = Signal()

    def __init__(self, root, queue, history, directory, parent=None, *, clock=time.time, factory=DownloadJob):
        super().__init__(parent)
        self.path = root / "subscriptions.json"
        self.queue, self.history, self.directory = queue, history, directory
        self.clock, self.factory = clock, factory
        self.feeds = {}
        self.closed = False
        self.error = ""
        self.active = self.job = self.round = None
        self.timer = QTimer(self)
        self.timer.setInterval(30000)
        self.timer.timeout.connect(self.tick)
        if not getattr(queue, "writable", False):
            self.error = "视频队列只读，订阅已停用"
            return
        queue.changed.connect(self._observe)
        try:
            if self.path.exists():
                data = json.loads(self.path.read_text(encoding="utf-8"))
                if data["version"] != 1 or not isinstance(data["feeds"], list):
                    raise ValueError
                for row in data["feeds"]:
                    feed = Feed(**row)
                    feed.validate()
                    if feed.url in self.feeds:
                        raise ValueError
                    self.feeds[feed.url] = feed
                for feed in self.feeds.values():
                    if feed.reservation:
                        page, key, ext = feed.reservation
                        task = matching_task(reversed(queue.tasks.values()), key, ext)
                        if task:
                            feed.seen[page] = [key, task["id"]]
                            # The process may have stopped before the history binding.
                            if not history.bind(history.record_parsed("video", page), task["id"]):
                                feed.enabled, feed.state = False, "store"
                        else:
                            feed.used = max(0, feed.used - 1)
                        feed.reservation = []
                        self._save()
                self._arm()
        except (ValueError, TypeError, AttributeError, OSError, KeyError):
            self.feeds.clear()
            self.error = "订阅记录异常，原文件已保留"

    def _arm(self):
        if not self.error and any(f.enabled for f in self.feeds.values()):
            if not self.timer.isActive():
                self.timer.start()
        else:
            self.timer.stop()
        self.changed.emit()

    def _save(self):
        if self.error:
            return False
        data = json.dumps(dict(version=1, feeds=[asdict(f) for f in self.feeds.values()])).encode()
        output = QSaveFile(str(self.path))
        output.setDirectWriteFallback(False)
        if (not output.open(QIODevice.WriteOnly) or output.write(data) != len(data) or not output.commit()):
            self.error = "订阅保存失败，已停止调度，请检查磁盘后重启"
            self._cancel()
        self._arm()
        return not self.error

    @Property(str, notify=changed)
    def problem(self):
        return self.error

    @Property("QVariantList", notify=changed)
    def rows(self):
        result = []
        for f in self.feeds.values():
            last = datetime.fromtimestamp(f.last).strftime("%m-%d %H:%M") if f.last else "未检查"
            status = "检查中" if f is self.active else MESSAGES[f.state]
            if f.retry > self.clock():
                status += datetime.fromtimestamp(f.retry).strftime(" · %m-%d %H:%M 后可试")
            today = datetime.fromtimestamp(self.clock()).date().toordinal()
            used = f.used if f.day >= today else 0
            result.append(dict(url=f.url, enabled=f.enabled, busy=f is self.active, status=status,
                detail=f"上次 {last} · 新集 {f.fresh} · 每轮 {f.batch} · 今日 {used}/{f.daily}"
                       f" · {f.start:02}–{f.end:02} 时" + ("（全天）" if f.start == f.end else "")))
        return result

    @Slot(str, bool, int, int, int, int, result=str)
    def subscribe(self, raw, baseline, start, end, batch, daily):
        if self.error:
            return self.error
        try:
            _, url = source(raw.strip())
            if url in self.feeds:
                return "该列表已订阅"
            feed = Feed(url, self.directory(), baseline, start, end, batch, daily, enabled=True)
            feed.validate()
        except (ValueError, TypeError):
            return "请核对 HTTPS 列表、时段、配额和本地目录"
        self.feeds[url] = feed
        self._save()
        return self.error

    @Slot(str, str)
    def action(self, url, command):
        f = self.feeds.get(url)
        if self.error or not f:
            return
        if command in ("pause", "remove"):
            if self.active is f:
                self._cancel()
            f.enabled, f.state = False, "paused"
            if command == "remove":
                del self.feeds[url]
        elif command == "resume" and not f.enabled:
            f.enabled, f.state, f.due = True, "ready", 0
        elif command == "check" and f.enabled and f is not self.active:
            f.due = 0
        else:
            return
        if self._save() and command in ("resume", "check"):
            self.tick()

    def _cancel(self):
        job, self.job = self.job, None
        self.active = self.round = None
        if job:
            job.cancel()

    def shutdown(self):
        self.closed = True
        self.timer.stop()
        self._cancel()

    def _stop(self, f, state):
        if f is self.active:
            self._cancel()
        f.state = state
        if state in ("rate", "network"):
            f.failures = min(6, f.failures + 1)
            f.retry = int(self.clock()) + (1800 if state == "rate" else 300) * 2**(f.failures - 1)
        else:
            f.enabled = False
        self._save()

    def _observe(self, task):
        if task.get("status") != "failed" or self.error or self.closed:
            return
        for f in self.feeds.values():
            if f.enabled and any(tid == task["id"] for _, tid in f.seen.values()):
                self._stop(f, failed_task_state(task))

    def tick(self):
        if self.closed or self.error or self.active or self.queue.closing:
            return
        now = int(self.clock())
        for f in self.feeds.values():
            if not f.enabled or max(f.due, f.retry) > now:
                continue
            gate = f.gate(now)
            if gate:
                if gate == "disk":
                    self._stop(f, gate)
                elif f.state != gate:
                    f.state = gate
                    self._save()
                continue
            failed = next((t for _, tid in f.seen.values() if tid and (t := self.queue.tasks.get(tid))
                           and t["status"] == "failed"), None)
            if failed:
                self._stop(f, failed_task_state(failed))
                continue
            self.active = f
            f.last, f.retry = now, 0
            self.round = self._check(f)
            self._advance(None)
            break

    def _advance(self, result):
        f = self.active
        try:
            operation, page = self.round.send(result)
        except StopIteration as done:
            if self.active is not f:  # A storage failure or policy stop already settled this round.
                return
            self.active = self.round = None
            if not self.error:
                f.state, f.failures = done.value, 0
                f.due = int(self.clock()) + INTERVAL
                self._save()
            return
        except (HistoryStorageError, OSError):
            self._stop(f, "store")
            return
        except (ValueError, TypeError, KeyError, AttributeError):
            self._stop(f, "network")
            return
        job = self.job = self.factory(self)
        job.completed.connect(self._finished)
        job.start(operation, page)
        self.changed.emit()

    @Slot(dict)
    def _finished(self, frame):
        job = self.sender()
        job.deleteLater()
        if self.job is not job:
            return
        self.job = None
        if frame.get("kind") != "result":
            self._stop(self.active, reason(str(frame.get("diagnostic", "")) + " " + str(frame.get("text", ""))))
        else:
            self._advance(frame)

    def _check(self, f):
        op, url = source(f.url)
        frame = yield op, url
        pages = tuple(p for p in snapshot(op, url, frame) if p not in f.seen)
        f.fresh = len(pages)
        if f.baseline:
            f.seen.update({p: ["", ""] for p in pages})
            f.baseline, f.fresh = False, 0
            return "baseline"
        for checked, page in enumerate(pages):
            # Bound metadata requests too, even on a long all-library feed.
            if checked >= f.batch or f.used >= f.daily:
                return "quota"
            target = yield "inspect_subscription", page
            height, codec, ext = target.get("height"), target.get("codec"), target.get("extension")
            try:
                key = version_key(page, f.directory, height, codec, ext)
            except (ValueError, TypeError):
                self._stop(f, "format")
                return
            store = self.history.store
            if store is None:
                raise HistoryStorageError
            item = library.public_identity(page)
            count, _ = store.page(site=item["site"], canonical_id=item["canonicalId"],
                                  part=item.get("part"), kind="video", status="present", limit=1)
            if count and store.verified_video(page, height=height, codec=codec, policy="quality", extension="."+ext):
                f.seen[page] = [key, ""]
                continue
            pending = (t for t in self.queue.tasks.values() if t["status"] in ("queued", "running", "paused"))
            if task := matching_task(pending, key, ext):
                f.seen[page] = [key, task["id"]]
                continue
            if gate := f.gate(int(self.clock())):
                if gate == "disk":
                    self._stop(f, gate)
                return gate
            # Reserve a daily slot before crossing the second durable store.
            f.reservation = [page, key, ext]
            f.used += 1
            if not self._save():
                return
            name = item["canonicalId"] + (f" P{item['part']}" if item.get("part") else "")
            task = self.queue.enqueue(url=page, name=name, directory=f.directory, height=height,
                                      video_codec=codec, policy="quality", reuse_pending=True)
            f.reservation = []
            if not task:
                f.used -= 1
                self._stop(f, "store")
                return
            f.seen[page] = [key, task["id"]]
            if task.get("already_pending"):
                f.used -= 1
            else:
                if not self.history.bind(self.history.record_parsed("video", page), task["id"]):
                    self._stop(f, "store")
                    return
            if not self._save():
                return
        return "done"
